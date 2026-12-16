"""
Auditoría para lecturas al RAG externo de otro proyecto.
Registra cada consulta en `audit_logs` sin persistir los fragmentos recuperados.
"""
import logging
from typing import Any, Optional
from uuid import UUID

from app.infra.clients.supabase_client import SupabaseClient
from app.services.audit.internal_audit_service import (
    ACTION_EXTERNAL_RAG_READ,
    ENTITY_EXTERNAL_RAG,
    audit_log,
)

logger = logging.getLogger(__name__)


def _as_valid_uuid(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


async def log_external_rag_read(
    *,
    user_id: Optional[str],
    session_id: Optional[str],
    project: str,
    endpoint: str,
    mode: str,
    status: str,
    chunks_count: int,
    sources: list[str],
    similarities: list[float] | None = None,
    latency_ms: int = 0,
    query_preview: Optional[str] = None,
    campaign_id: Optional[str] = None,
    channel: str = "chat",
    olivia_rag_used: Optional[bool] = None,
    error: Optional[str] = None,
    supabase: Any = None,
) -> None:
    """
    Registra una consulta de solo lectura al RAG externo en `audit_logs`.
    Es no bloqueante: un error de auditoría nunca interrumpe el chat.
    """
    try:
        db_client = supabase or SupabaseClient().admin
        valid_user_id = _as_valid_uuid(user_id)
        valid_session_id = _as_valid_uuid(session_id)

        metadata: dict[str, Any] = {
            "source_project": project,
            "endpoint": endpoint,
            "mode": mode,
            "status": status,
            "chunks_count": chunks_count,
            "sources": sources,
            "similarities": similarities or [],
            "latency_ms": latency_ms,
            "channel": channel,
            "read_only": True,
            "stored_in_olivia_rag": False,
        }
        if session_id:
            metadata["session_id"] = session_id
        if user_id and not valid_user_id:
            metadata["actor_ref"] = str(user_id)
        if campaign_id:
            metadata["campaign_id"] = str(campaign_id)
        if query_preview:
            metadata["query_preview"] = query_preview[:120]
        if olivia_rag_used is not None:
            metadata["olivia_rag_used"] = bool(olivia_rag_used)
        if error:
            metadata["error"] = error[:300]

        description = (
            f"Consulta de solo lectura al RAG externo '{project}' "
            f"(estado={status}, fragmentos={chunks_count}, {latency_ms}ms)"
        )

        await audit_log(
            supabase=db_client,
            user_id=valid_user_id,
            action=ACTION_EXTERNAL_RAG_READ,
            entity_type=ENTITY_EXTERNAL_RAG,
            entity_id=valid_session_id,
            metadata=metadata,
            description=description,
        )
    except Exception as exc:
        logger.warning(
            "Error registrando auditoría de RAG externo project=%s error=%s",
            project,
            str(exc),
        )
