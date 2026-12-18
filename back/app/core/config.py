from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):

    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # External Services
    ollama_base_url: str
    qwen_tts_url: str 
    redis_url: str
    transcripts_dir: str = "/app/transcripts"
    speech_analytics_webhook_url: str = ""
    speech_analytics_ws_url: str = ""
    speech_analytics_account_id: str = ""
    speech_analytics_api_key: str = ""
    supabase_url: str = ""
    supabase_key: str = ""
    supabase_service_key: str = ""
    database_url: str = ""
    supabase_jwt_secret: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8083,http://127.0.0.1:8083,http://localhost:8080,http://127.0.0.1:8080,http://10.130.30.40:8080"

    # External Read-Only RAG (ej. API REST / pgvector de otro proyecto)
    external_rag_enabled: bool = False
    external_rag_name: str = "external_rag"
    external_rag_url: str = ""
    external_rag_api_key: str = ""
    external_rag_auth_header: str = "Authorization"
    external_rag_auth_scheme: str = "Bearer"
    external_rag_apikey_header: str = ""
    external_rag_forward_auth: bool = False
    external_rag_mode: str = "rest"  # "rest" | "rest_query" | "pgvector_rpc"
    external_rag_timeout_seconds: float = 8.0
    external_rag_top_k: int = 3
    external_rag_min_similarity: float = 0.55

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore"
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()
