import asyncio
import logging
from typing import Any, Optional

from app.domain.interfaces.external_rag_repository import IExternalRagRepository
from app.services.audit.external_rag_audit_service import log_external_rag_read
from app.services.llm.model_router import is_generic_chat, is_trivial_or_interjection

logger = logging.getLogger(__name__)


def format_external_rag_chunks(chunks: list[dict[str, Any]], project_name: str) -> tuple[str, list[str]]:
    """
    Formatea fragmentos recuperados de un RAG externo en un bloque de contexto
    de solo lectura para inyectar al prompt del LLM sin almacenarlos en OlivIA.
    """
    if not chunks:
        return "", []

    fragments: list[str] = []
    sources: list[str] = []

    for chunk in chunks:
        content = (chunk.get("content") or "").strip()
        if not content:
            continue

        source = str(chunk.get("source_id") or "documento_externo")
        metadata = chunk.get("metadata") or {}
        section = metadata.get("section_title", "")
        version = metadata.get("document_version", "")
        similarity = chunk.get("similarity")

        sources.append(source)
        header = f"### Fuente externa ({project_name}): {source}"
        if version:
            header += f" (v{version})"
        if section:
            header += f" — {section}"
        if similarity is not None:
            header += f" (similitud: {float(similarity):.2f})"

        fragments.append(f"{header}\n{content}")

    if not fragments:
        return "", []

    context_block = (
        f"## CONTEXTO RAG EXTERNO (solo lectura — proyecto: {project_name}):\n\n"
        + "\n\n".join(fragments)
    )
    return context_block, sources


async def fetch_external_rag_context(
    query_text: str,
    *,
    external_rag_repository: IExternalRagRepository | None,
    query_embedding: list[float] | None = None,
    k: int | None = None,
    access_context: dict[str, Any] | None = None,
    source_config: dict[str, Any] | None = None,
    auth_token: Optional[str] = None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
    campaign_id: Optional[str] = None,
    channel: str = "chat",
    audit_supabase: Any = None,
    await_audit: bool = False,
) -> tuple[str, dict[str, Any]]:
    """
    Lee contexto de un RAG externo en paralelo con el de OlivIA sin persistir
    sus chunks en el RAG de OlivIA, y registra la consulta en auditoría.
    """
    empty_info: dict[str, Any] = {
        "used": False,
        "sources": [],
        "project": None,
        "status": "disabled",
        "chunks_count": 0,
        "latency_ms": 0,
    }

    if not query_text or is_generic_chat(query_text) or is_trivial_or_interjection(query_text):
        return "", empty_info

    if not external_rag_repository or not external_rag_repository.is_configured(source_config):
        return "", empty_info

    result = await external_rag_repository.search(
        query_text,
        query_embedding=query_embedding,
        k=k,
        access_context=access_context,
        source_config=source_config,
        auth_token=auth_token,
    )

    chunks = result.get("chunks") or []
    project_name = str(result.get("project") or "external_rag")
    formatted_context, sources = format_external_rag_chunks(chunks, project_name)
    similarities = [
        round(float(c["similarity"]), 4)
        for c in chunks
        if c.get("similarity") is not None
    ]

    info: dict[str, Any] = {
        "used": bool(formatted_context),
        "sources": sources,
        "project": project_name,
        "status": result.get("status", "unknown"),
        "chunks_count": len(sources),
        "latency_ms": int(result.get("latency_ms", 0)),
    }

    audit_coro = log_external_rag_read(
        user_id=user_id,
        session_id=session_id,
        project=project_name,
        endpoint=str(result.get("endpoint") or ""),
        mode=str(result.get("mode") or "rest"),
        status=str(result.get("status") or "unknown"),
        chunks_count=len(sources),
        sources=sources,
        similarities=similarities,
        latency_ms=int(result.get("latency_ms", 0)),
        query_preview=query_text,
        campaign_id=campaign_id,
        channel=channel,
        error=result.get("error"),
        supabase=audit_supabase,
    )

    if await_audit:
        await audit_coro
    else:
        asyncio.create_task(audit_coro)

    return formatted_context, info
