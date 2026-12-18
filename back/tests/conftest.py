import os


os.environ["SECRET_KEY"] = "test-only-secret-key"
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:11434"
os.environ["QWEN_TTS_URL"] = "http://127.0.0.1:8880"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/0"
os.environ["SUPABASE_URL"] = "https://test-project.supabase.co"
os.environ["SUPABASE_KEY"] = "test-anon-key"
os.environ["SUPABASE_SERVICE_KEY"] = "test-service-key"
os.environ["SUPABASE_JWT_SECRET"] = "test-jwt-secret"
