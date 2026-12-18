import logging
import asyncio
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.security import APIKeyHeader
from app.services.auth.auth_service import AuthService
from app.infra.clients.supabase_client import SupabaseClient
from fastapi.security import APIKeyHeader



logger = logging.getLogger(__name__)

security = HTTPBearer(auto_error=False)
auth_service = AuthService()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> dict:

    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    payload = await asyncio.to_thread(auth_service.decode_token, token)

    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return auth_service.get_user_from_token(payload)


async def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    user_role = current_user.get("role", "").lower()
    if user_role != "admin":
        raise HTTPException(
            status_code=403,
            detail="No tienes permisos de administrador para acceder a esta sección.",
        )
    return current_user

async def require_campaign_member(current_user: dict = Depends(get_current_user)) -> dict:
    user_role = current_user.get("role", "").lower()
    if user_role != "campaign_member":
        raise HTTPException(
            status_code=403,
            detail="No tienes permisos de miembro de campaña para acceder a esta sección.",
        )
    return current_user

async def require_admin_or_qa(current_user: dict = Depends(get_current_user)) -> dict:
    user_role = current_user.get("role", "").lower()
    functional_role = (current_user.get("functional_role") or "").lower()
    
    if user_role == "admin" or "qa" in functional_role or "quality" in functional_role:
        return current_user

    # Fallback to check DB if functional_role is not in JWT
    from app.infra.clients.supabase_client import SupabaseClient
    import asyncio
    
    try:
        supabase = SupabaseClient().admin
        user_id = current_user.get("id")
        
        if user_id:
            # Check employee_profiles for position_id
            emp_res = await asyncio.to_thread(
                lambda: supabase.table("employee_profiles")
                .select("position_id")
                .eq("user_id", user_id)
                .execute()
            )
            if emp_res.data and emp_res.data[0].get("position_id"):
                pos_id = emp_res.data[0]["position_id"]
                pos_res = await asyncio.to_thread(
                    lambda: supabase.table("positions")
                    .select("position_name")
                    .eq("position_id", pos_id)
                    .execute()
                )
                if pos_res.data:
                    db_functional_role = pos_res.data[0].get("position_name", "").lower()
                    if "qa" in db_functional_role or "quality" in db_functional_role:
                        current_user["functional_role"] = db_functional_role
                        return current_user
    except Exception as e:
        logger.warning(f"Error checking QA permissions in DB: {e}")
        
    raise HTTPException(
        status_code=403,
        detail="Se requieren permisos de administrador o QA para acceder a esta sección.",
    )

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

async def verify_api_key(
    api_key: str = Depends(api_key_header),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> dict:
    token = api_key
    if not token and credentials:
        token = credentials.credentials

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta API Key de autenticación externa",
        )

    import asyncio
    
    try:
        supabase = SupabaseClient().admin
        
        # Consultar la base de datos para verificar la key
        res = await asyncio.to_thread(
            lambda: supabase.table("api_keys")
            .select("*")
            .eq("api_key", token)
            .eq("is_active", True)
            .execute()
        )

        if not res.data:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API Key inválida o inactiva",
            )
            
        client_data = res.data[0]
        
        # Devolver una estructura que simula un "usuario" para que el resto del sistema no se rompa
        return {
            "id": client_data["id"],
            "client_name": client_data["client_name"],
            "role": "external_api",
            "tenant_id": client_data.get("tenant_id"),
            "allowed_campaign_ids": [
                str(campaign_id)
                for campaign_id in (client_data.get("allowed_campaign_ids") or [])
            ],
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error verificando API Key: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno verificando credenciales",
        )


async def get_current_user_or_api_key(
    api_key: str = Depends(api_key_header),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> dict:
    """Acepta autenticación por JWT de usuario o por API Key para consumo externo/M2M."""
    if credentials:
        try:
            payload = await asyncio.to_thread(auth_service.decode_token, credentials.credentials)
            if payload:
                user = auth_service.get_user_from_token(payload)
                if user:
                    return user
        except Exception:
            pass

    token = api_key or (credentials.credentials if credentials else None)
    if token:
        try:
            from app.core.config import get_settings
            cfg = get_settings()
            if cfg.supabase_service_key and token == cfg.supabase_service_key:
                return {"id": "service-role", "client_name": "SpeechAnalytics", "role": "service_role"}

            supabase = SupabaseClient().admin
            res = await asyncio.to_thread(
                lambda: supabase.table("api_keys")
                .select("*")
                .eq("api_key", token)
                .eq("is_active", True)
                .execute()
            )
            if res.data:
                client_data = res.data[0]
                return {
                    "id": client_data["id"],
                    "client_name": client_data.get("client_name", "ExternalClient"),
                    "role": "external_api",
                }
        except Exception as e:
            logger.warning(f"Error verificando API Key o Service Key: {e}")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales no válidas. Se requiere Bearer Token o X-API-Key.",
        headers={"WWW-Authenticate": "Bearer"},
    )
