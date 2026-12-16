from dataclasses import dataclass
import logging
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.domain.interfaces.external_rag_repository import IExternalRagRepository
from app.rag.embending import embed_text

logger = logging.getLogger(__name__)

EmbedFn = Callable[[str], Awaitable[list[float]]]


@dataclass
class ExternalRagConfig:
    """Configuración de conexión de solo lectura hacia un RAG externo."""

    enabled: bool = False
    name: str = "external_rag"
    url: str = ""
    api_key: str = ""
    auth_header: str = "Authorization"
    auth_scheme: str = "Bearer"
    apikey_header: str = ""
    forward_auth: bool = False
    mode: str = "rest"  # "rest" | "rest_query" | "pgvector_rpc"
    timeout_seconds: float = 8.0
    top_k: int = 3
    min_similarity: float = 0.55

    @classmethod
    def from_settings(cls, settings: Any) -> "ExternalRagConfig":
        return cls(
            enabled=bool(getattr(settings, "external_rag_enabled", False)),
            name=str(getattr(settings, "external_rag_name", "external_rag") or "external_rag"),
            url=str(getattr(settings, "external_rag_url", "") or "").strip(),
            api_key=str(getattr(settings, "external_rag_api_key", "") or "").strip(),
            auth_header=str(getattr(settings, "external_rag_auth_header", "Authorization") or "Authorization"),
            auth_scheme=str(getattr(settings, "external_rag_auth_scheme", "Bearer") or ""),
            apikey_header=str(getattr(settings, "external_rag_apikey_header", "") or "").strip(),
            forward_auth=bool(getattr(settings, "external_rag_forward_auth", False)),
            mode=str(getattr(settings, "external_rag_mode", "rest") or "rest").lower(),
            timeout_seconds=float(getattr(settings, "external_rag_timeout_seconds", 8.0) or 8.0),
            top_k=int(getattr(settings, "external_rag_top_k", 3) or 3),
            min_similarity=float(getattr(settings, "external_rag_min_similarity", 0.55)),
        )


def sanitize_endpoint_url(url: str) -> str:
    """Elimina query string, fragmentos y credenciales embebidas para auditoría segura."""
    if not url:
        return ""
    try:
        parsed = urlsplit(url.strip())
        netloc = parsed.hostname or ""
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))
    except Exception:
        return ""


class ExternalRagRepository(IExternalRagRepository):
    """
    Cliente HTTP de solo lectura para consultar un RAG externo (API REST o
    endpoint RPC respaldado por pgvector) sin almacenar fragmentos en OlivIA.
    """

    def __init__(
        self,
        config: ExternalRagConfig | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        embed_fn: EmbedFn | None = None,
    ):
        self.config = config or ExternalRagConfig()
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=min(5.0, max(1.0, self.config.timeout_seconds)),
                read=max(1.0, self.config.timeout_seconds),
                write=5.0,
                pool=5.0,
            ),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
        self._embed_fn: EmbedFn = embed_fn or embed_text

    def _resolve_config(self, source_config: dict[str, Any] | None = None) -> ExternalRagConfig:
        if not source_config:
            return self.config

        return ExternalRagConfig(
            enabled=bool(source_config.get("enabled", True if source_config.get("url") else self.config.enabled)),
            name=str(source_config.get("name") or self.config.name or "external_rag"),
            url=str(source_config.get("url") or self.config.url or "").strip(),
            api_key=str(source_config.get("api_key") if source_config.get("api_key") is not None else self.config.api_key).strip(),
            auth_header=str(source_config.get("auth_header") or self.config.auth_header or "Authorization"),
            auth_scheme=str(source_config.get("auth_scheme") if source_config.get("auth_scheme") is not None else self.config.auth_scheme),
            apikey_header=str(source_config.get("apikey_header") if source_config.get("apikey_header") is not None else self.config.apikey_header).strip(),
            forward_auth=bool(source_config.get("forward_auth") if source_config.get("forward_auth") is not None else self.config.forward_auth),
            mode=str(source_config.get("mode") or self.config.mode or "rest").lower(),
            timeout_seconds=float(source_config.get("timeout_seconds") or self.config.timeout_seconds or 8.0),
            top_k=int(source_config.get("top_k") or self.config.top_k or 3),
            min_similarity=float(
                source_config.get("min_similarity")
                if source_config.get("min_similarity") is not None
                else self.config.min_similarity
            ),
        )

    def is_configured(self, source_config: dict[str, Any] | None = None) -> bool:
        cfg = self._resolve_config(source_config)
        return bool(cfg.enabled and cfg.url)

    @staticmethod
    def _build_headers(
        cfg: ExternalRagConfig,
        extra_headers: dict[str, str] | None = None,
        auth_token: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if cfg.api_key:
            if cfg.auth_scheme:
                headers[cfg.auth_header] = f"{cfg.auth_scheme} {cfg.api_key}"
            else:
                headers[cfg.auth_header] = cfg.api_key

            if cfg.apikey_header:
                headers[cfg.apikey_header] = cfg.api_key
            elif cfg.mode == "pgvector_rpc" and "/rest/v1/" in cfg.url and "apikey" not in headers:
                headers["apikey"] = cfg.api_key
        elif cfg.forward_auth and auth_token:
            token_value = auth_token.strip()
            if token_value.lower().startswith("bearer "):
                headers["Authorization"] = token_value
            else:
                headers["Authorization"] = f"Bearer {token_value}"

        if extra_headers:
            headers.update(extra_headers)
        return headers

    @staticmethod
    def _extract_raw_items(data: Any) -> list[dict[str, Any]]:
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]

        if isinstance(data, dict):
            if data.get("success") is False:
                return []

            for key in ("results", "chunks", "documents", "matches", "sources", "data", "items"):
                value = data.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
                if isinstance(value, str) and value.strip():
                    return [{"content": value.strip(), "source": data.get("source") or "external_rag"}]

            for text_key in ("context", "text", "answer", "content"):
                value = data.get(text_key)
                if isinstance(value, str) and value.strip():
                    return [{
                        "content": value.strip(),
                        "source": data.get("source") or data.get("source_id") or "external_rag",
                        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                    }]

        return []

    @staticmethod
    def _normalize_chunks(
        raw_items: list[dict[str, Any]],
        *,
        min_similarity: float,
        top_k: int,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []

        for item in raw_items:
            content = (
                item.get("content")
                or item.get("text")
                or item.get("chunk")
                or item.get("page_content")
                or item.get("body")
                or item.get("excerpt")
                or ""
            )
            if not isinstance(content, str) or not content.strip():
                continue

            similarity: float | None = None
            if item.get("similarity") is not None:
                similarity = float(item["similarity"])
            elif item.get("score") is not None:
                similarity = float(item["score"])
            elif item.get("distance") is not None:
                similarity = max(0.0, 1.0 - float(item["distance"]))

            if similarity is not None and similarity < min_similarity:
                continue

            metadata = dict(item["metadata"]) if isinstance(item.get("metadata"), dict) else {}
            if item.get("documentVersion") is not None and "document_version" not in metadata:
                metadata["document_version"] = str(item["documentVersion"])
            if item.get("documentId") is not None and "document_id" not in metadata:
                metadata["document_id"] = item["documentId"]
            if item.get("chunkId") is not None and "chunk_id" not in metadata:
                metadata["chunk_id"] = item["chunkId"]
            if item.get("chunkIndex") is not None and "chunk_index" not in metadata:
                metadata["chunk_index"] = item["chunkIndex"]

            source_id = str(
                item.get("source_id")
                or item.get("source")
                or item.get("documentTitle")
                or item.get("document_name")
                or item.get("filename")
                or item.get("title")
                or metadata.get("source")
                or metadata.get("filename")
                or item.get("documentId")
                or item.get("id")
                or "documento_externo"
            )

            normalized.append(
                {
                    "content": content.strip(),
                    "similarity": similarity,
                    "source_id": source_id,
                    "metadata": metadata,
                }
            )
            if len(normalized) >= top_k:
                break

        return normalized

    async def search(
        self,
        query_text: str,
        *,
        query_embedding: list[float] | None = None,
        k: int | None = None,
        access_context: dict[str, Any] | None = None,
        source_config: dict[str, Any] | None = None,
        auth_token: str | None = None,
    ) -> dict[str, Any]:
        cfg = self._resolve_config(source_config)
        sanitized_url = sanitize_endpoint_url(cfg.url)
        effective_k = k or cfg.top_k

        if not cfg.enabled or not cfg.url:
            return {
                "chunks": [],
                "project": cfg.name,
                "mode": cfg.mode,
                "endpoint": sanitized_url,
                "latency_ms": 0,
                "status": "disabled",
                "error": None,
            }

        start = time.perf_counter()
        try:
            if cfg.mode == "pgvector_rpc":
                embedding = query_embedding
                if embedding is None:
                    embedding = await self._embed_fn(query_text)
                payload: dict[str, Any] = {
                    "query_embedding": embedding,
                    "match_count": effective_k,
                }
                if source_config and isinstance(source_config.get("rpc_params"), dict):
                    payload.update(source_config["rpc_params"])
            elif cfg.mode == "rest_query":
                payload = {"query": query_text}
                if source_config and isinstance(source_config.get("extra_params"), dict):
                    payload.update(source_config["extra_params"])
            else:
                payload = {
                    "query": query_text,
                    "top_k": effective_k,
                    "k": effective_k,
                    "match_count": effective_k,
                }
                if access_context:
                    safe_context = {
                        key: str(access_context[key])
                        for key in ("campaign_id", "department_id", "tenant_id")
                        if access_context.get(key)
                    }
                    if safe_context:
                        payload["context"] = safe_context
                if source_config and isinstance(source_config.get("extra_params"), dict):
                    payload.update(source_config["extra_params"])

            extra_headers = (
                source_config.get("headers")
                if source_config and isinstance(source_config.get("headers"), dict)
                else None
            )
            headers = self._build_headers(
                cfg,
                extra_headers=extra_headers,
                auth_token=auth_token,
            )

            response = await self._client.post(
                cfg.url,
                json=payload,
                headers=headers,
                timeout=cfg.timeout_seconds,
            )
            response.raise_for_status()
            raw_data = response.json()
            raw_items = self._extract_raw_items(raw_data)
            chunks = self._normalize_chunks(
                raw_items,
                min_similarity=cfg.min_similarity,
                top_k=effective_k,
            )
            latency_ms = int((time.perf_counter() - start) * 1000)

            return {
                "chunks": chunks,
                "project": cfg.name,
                "mode": cfg.mode,
                "endpoint": sanitized_url,
                "latency_ms": latency_ms,
                "status": "success" if chunks else "empty",
                "error": None,
            }

        except httpx.TimeoutException as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            logger.warning(
                "External RAG timeout project=%s endpoint=%s latency_ms=%d error=%s",
                cfg.name,
                sanitized_url,
                latency_ms,
                str(exc),
            )
            return {
                "chunks": [],
                "project": cfg.name,
                "mode": cfg.mode,
                "endpoint": sanitized_url,
                "latency_ms": latency_ms,
                "status": "timeout",
                "error": str(exc)[:300],
            }
        except Exception as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            logger.warning(
                "External RAG search failed project=%s endpoint=%s latency_ms=%d error=%s",
                cfg.name,
                sanitized_url,
                latency_ms,
                str(exc),
            )
            return {
                "chunks": [],
                "project": cfg.name,
                "mode": cfg.mode,
                "endpoint": sanitized_url,
                "latency_ms": latency_ms,
                "status": "error",
                "error": str(exc)[:300],
            }

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
