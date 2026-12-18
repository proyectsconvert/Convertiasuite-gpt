import hashlib
import os
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address


def _api_key_bucket(api_key: str) -> str:
    digest = hashlib.sha256(api_key.strip().encode("utf-8")).hexdigest()[:16]
    return f"apikey:{digest}"


def get_client_identifier(request: Request) -> str:
    api_key = request.headers.get("X-API-Key")
    if api_key and api_key.strip():
        return _api_key_bucket(api_key)

    user_id = request.headers.get("X-User-ID")
    if user_id and user_id.strip():
        return f"user:{user_id.strip()}"

    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        ip = forwarded_for.split(",")[0].strip()
        if ip:
            return f"ip:{ip}"

    return f"ip:{get_remote_address(request)}"


REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/1")

limiter = Limiter(
    key_func=get_client_identifier,
    storage_uri=REDIS_URL,
    swallow_errors=True, 
)
