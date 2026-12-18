from app.core.config import Settings


def test_default_cors_allows_vite_development_origins(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    settings = Settings(
        _env_file=None,
        secret_key="test-only-secret-key",
        ollama_base_url="http://127.0.0.1:11434",
        qwen_tts_url="http://127.0.0.1:8880",
        redis_url="redis://127.0.0.1:6379/0",
    )

    origins = settings.cors_origins.split(",")
    assert "http://localhost:5173" in origins
    assert "http://127.0.0.1:5173" in origins
