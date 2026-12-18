from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
import logging
import uuid
import time
import asyncio
from datetime import datetime, UTC
from typing import Optional

from slowapi.errors import RateLimitExceeded
from app.security.rate_limiting import limiter
from app.services.audit.api_audit_service import log_api_request

from app.dependencies.auth import verify_api_key
from app.services.chat.chat_service import process_chat
from app.dependencies.chat_deps import (
    get_llm_provider,
    get_memory_repo,
    get_document_manager,
    get_intent_classifier,
    get_rag_repository,
    get_external_rag_repository,
    get_campaign_repository,
    log_agent_query,
    classify_query_safely
)
from app.schemas.chat import ChatRequest
from app.security.external_access import (
    AmbiguousCampaignNameError,
    build_external_access_context,
    resolve_campaign_context_by_name,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/v1/external",
    tags=["external-api"],
    dependencies=[Depends(verify_api_key)]
)


_B2B_NAMESPACE = uuid.UUID("a1b2c3d4-e5f6-7890-abcd-ef1234567890")


class ExternalChatResponse(BaseModel):
    status: str = Field(..., description="Estado de la petición (ej. 'success')")
    session_id: str = Field(..., description="ID de la sesión de chat (UUID). Envíalo en futuros mensajes para continuar el hilo.")
    response: str = Field(..., description="Respuesta generada por el agente de Inteligencia Artificial.")
    timestamp: str = Field(..., description="Fecha y hora UTC en que se generó la respuesta (ISO 8601).")


class ExternalChatRequest(BaseModel):
    session_id: Optional[str] = Field(
        None,
        description="ID de la sesión para continuar una conversación existente. Si se omite, se crea una nueva."
    )
    end_user_id: str = Field(
        ...,
        description="Identificador único del usuario final en tu plataforma (ej. número telefónico o ID de base de datos)."
    )
    message: str = Field(
        ...,
        description="Mensaje de texto enviado por el usuario."
    )
    campaign_id: Optional[uuid.UUID] = Field(
        None,
        description="UUID interno de una campaña autorizada en OlivIA."
    )
    campaign_name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=120,
        description="Nombre de una campaña autorizada tal como aparece en OlivIA. Se ignoran mayúsculas y espacios sobrantes."
    )
    use_external_rag: Optional[bool] = Field(
        None,
        description="Permite habilitar o deshabilitar la lectura en paralelo del RAG externo configurado."
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "end_user_id": "cliente_54321",
                "message": "Hola, ¿pueden darme información sobre mis deudas?",
                "campaign_name": "Tigo",
            }
        },
    )


async def _ensure_b2b_user_exists(
    supabase_admin,
    user_id: str,
    tenant_id: str,
    end_user_id: str,
) -> None:

    try:
        fake_email = f"b2b_{user_id}@external.olivia.internal"

        supabase_admin.auth.admin.create_user({
            "id": user_id,
            "email": fake_email,
            "email_confirm": True,
            "user_metadata": {
                "type": "b2b_external",
                "tenant_id": tenant_id,
                "end_user_id": end_user_id,
            },
        })
        logger.info(
            "Usuario B2B creado en auth.users user_id=%s tenant_id=%s end_user_id=%s",
            user_id, tenant_id, end_user_id,
        )
    except Exception as e:
        err_msg = str(e)
        # "already exists" / duplicado → comportamiento esperado en peticiones posteriores
        if any(kw in err_msg.lower() for kw in ("already", "duplicate", "23505")):
            logger.debug("Usuario B2B ya existe en auth.users user_id=%s (OK)", user_id)
        else:
            # Cualquier otro error lo registramos pero NO bloqueamos el flujo;
            # el peor caso es que create_session falle con FK y se maneje arriba.
            logger.warning(
                "No se pudo garantizar usuario B2B en auth.users user_id=%s error=%s",
                user_id, err_msg,
            )

@router.post(
    "/chat",
    response_model=ExternalChatResponse,
    summary="Enviar mensaje a OlivIA",
    description=(
        "Procesa un mensaje de texto de un usuario externo y devuelve la respuesta "
        "generada por la Inteligencia Artificial. "
        "Requiere pasar el token en el header `X-API-Key`."
    ),
)
@limiter.limit("30/minute")
async def external_chat(
    request: Request,
    payload: ExternalChatRequest,
    current_tenant: dict = Depends(verify_api_key),
    llm_provider=Depends(get_llm_provider),
    memory_repo=Depends(get_memory_repo),
    document_manager=Depends(get_document_manager),
    intent_classifier=Depends(get_intent_classifier),
    rag_repository=Depends(get_rag_repository),
    campaign_repository=Depends(get_campaign_repository),
    external_rag_repository=Depends(get_external_rag_repository),
):
    request_start = time.perf_counter()
    api_key_id = str(current_tenant["id"])
    tenant_id = current_tenant.get("tenant_id")
    if not tenant_id:
        raise HTTPException(
            status_code=503,
            detail="La API Key no tiene un tenant configurado",
        )
    tenant_id = str(tenant_id)
    session_id_out = None
    full_response = ""
    status_code = 500
    error_detail = None
    internal_user_id = None
    resolved_campaign_id = None

    try:
        if payload.campaign_id and payload.campaign_name:
            raise HTTPException(
                status_code=422,
                detail="Envía campaign_id o campaign_name, no ambos",
            )

        internal_request = ChatRequest(
            message=payload.message,
            session_id=payload.session_id,
            user_role="default",
            use_external_rag=payload.use_external_rag,
        )

        internal_user_id = str(
            uuid.uuid5(_B2B_NAMESPACE, f"b2b_{tenant_id}_{payload.end_user_id}")
        )

        allowed_campaign_ids = current_tenant.get("allowed_campaign_ids") or []
        agent_context = None
        if payload.campaign_id:
            access_context = build_external_access_context(
                tenant_id=tenant_id,
                user_id=internal_user_id,
                campaign_id=payload.campaign_id,
                allowed_campaign_ids=allowed_campaign_ids,
            )
            resolved_campaign_id = str(access_context["campaign_id"])
            if campaign_repository and hasattr(campaign_repository, "get_campaign_context_by_id"):
                agent_context = await campaign_repository.get_campaign_context_by_id(
                    resolved_campaign_id,
                    campaign_role="bot_externo",
                )
            if not agent_context:
                raise HTTPException(
                    status_code=404,
                    detail="Campaña no encontrada o inactiva",
                )
        elif payload.campaign_name:
            try:
                if campaign_repository:
                    agent_context = await resolve_campaign_context_by_name(
                        campaign_repository,
                        payload.campaign_name,
                        allowed_campaign_ids=allowed_campaign_ids,
                    )
            except AmbiguousCampaignNameError as exc:
                raise HTTPException(
                    status_code=409,
                    detail="El nombre coincide con más de una campaña autorizada; usa campaign_id",
                ) from exc
            if not agent_context:
                raise HTTPException(
                    status_code=404,
                    detail="No se encontró una campaña autorizada con ese nombre",
                )
            resolved_campaign_id = str(agent_context["campaign_id"])
            access_context = build_external_access_context(
                tenant_id=tenant_id,
                user_id=internal_user_id,
                campaign_id=resolved_campaign_id,
                allowed_campaign_ids=allowed_campaign_ids,
            )
        else:
            access_context = build_external_access_context(
                tenant_id=tenant_id,
                user_id=internal_user_id,
                campaign_id=None,
                allowed_campaign_ids=allowed_campaign_ids,
            )

        supabase_admin = memory_repo.db.client.admin
        await _ensure_b2b_user_exists(
            supabase_admin, internal_user_id, tenant_id, payload.end_user_id
        )

        resolved_external_rag = (
            external_rag_repository
            if hasattr(external_rag_repository, "search") and hasattr(external_rag_repository, "is_configured")
            else None
        )

        stream, model, session_id_out, rag_info = await process_chat(
            internal_request,
            llm_provider,
            memory_repo,
            user_id=internal_user_id,
            document_manager=document_manager,
            intent_classifier=intent_classifier,
            rag_repository=rag_repository,
            access_context=access_context,
            campaign_context=agent_context,
            agent_mode=bool(agent_context),
            external_rag_repository=resolved_external_rag,
            audit_channel="external_api",
        )

        full_response = ""
        async for chunk in stream:
            if chunk:
                full_response += chunk

        if agent_context:
            query_category = await classify_query_safely(intent_classifier, payload.message)
            await log_agent_query(
                campaign_repository,
                user_id=internal_user_id,
                campaign_id=agent_context["campaign_id"],
                campaign_role=agent_context["campaign_role"],
                query_text=payload.message,
                query_category=query_category,
                rag_used=rag_info.get("used", False),
                rag_sources=rag_info.get("sources", []),
            )

        status_code = 200
        result = {
            "status": "success",
            "session_id": session_id_out,
            "response": full_response,
            "timestamp": datetime.now(UTC).isoformat(),
        }

        asyncio.create_task(log_api_request(
            api_key_id=api_key_id,
            endpoint="/v1/external/chat",
            method="POST",
            status_code=status_code,
            end_user_id=payload.end_user_id,
            internal_user_id=internal_user_id,
            campaign_id=resolved_campaign_id,
            session_id=session_id_out,
            duration_ms=int((time.perf_counter() - request_start) * 1000),
            message_preview=payload.message,
            response_preview=full_response,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        ))

        return result

    except RateLimitExceeded:
        raise
    except HTTPException:
        raise
    except Exception as e:
        error_detail = str(e)
        logger.error(f"Error procesando chat B2B externo: {e}", exc_info=True)

        asyncio.create_task(log_api_request(
            api_key_id=api_key_id,
            endpoint="/v1/external/chat",
            method="POST",
            status_code=500,
            end_user_id=payload.end_user_id,
            internal_user_id=internal_user_id,
            campaign_id=resolved_campaign_id,
            duration_ms=int((time.perf_counter() - request_start) * 1000),
            message_preview=payload.message,
            error_detail=error_detail,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        ))

        raise HTTPException(
            status_code=500,
            detail="Error interno procesando la solicitud externa",
        )
