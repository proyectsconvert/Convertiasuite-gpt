from abc import ABC, abstractmethod
from typing import Any


class IExternalRagRepository(ABC):
    """
    Contrato de solo lectura para consultar un RAG externo sin almacenar
    sus fragmentos ni documentos en el RAG propio de OlivIA.
    """

    @abstractmethod
    def is_configured(self, source_config: dict[str, Any] | None = None) -> bool:
        """Indica si existe un origen de RAG externo habilitado y listo para consultar."""
        pass

    @abstractmethod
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
        """
        Consulta el RAG externo en modo solo lectura.

        Retorna:
            {
                "chunks": list[dict],
                "project": str,
                "mode": str,
                "endpoint": str,
                "latency_ms": int,
                "status": str,  # "success" | "empty" | "disabled" | "error" | "timeout"
                "error": str | None,
            }
        """
        pass
