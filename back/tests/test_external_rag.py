import os
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def _install_test_stubs():
    """Instala stubs mínimos solo cuando faltan dependencias en el entorno local."""
    if "httpx" not in sys.modules:
        fake_httpx = types.ModuleType("httpx")

        class FakeTimeoutException(Exception):
            pass

        class FakeTimeout:
            def __init__(self, *args, **kwargs):
                pass

        class FakeLimits:
            def __init__(self, *args, **kwargs):
                pass

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def post(self, *args, **kwargs):
                raise NotImplementedError

            async def aclose(self):
                pass

        fake_httpx.TimeoutException = FakeTimeoutException
        fake_httpx.Timeout = FakeTimeout
        fake_httpx.Limits = FakeLimits
        fake_httpx.AsyncClient = FakeAsyncClient
        sys.modules["httpx"] = fake_httpx

    if "app.rag.embending" not in sys.modules:
        try:
            import app.rag.embending  # noqa: F401
        except Exception:
            fake_emb = types.ModuleType("app.rag.embending")

            async def _fake_embed_text(text: str):
                return [0.1, 0.2, 0.3]

            fake_emb.embed_text = _fake_embed_text
            sys.modules["app.rag.embending"] = fake_emb

    if "app.infra.clients.supabase_client" not in sys.modules:
        try:
            import app.infra.clients.supabase_client  # noqa: F401
        except Exception:
            fake_supa = types.ModuleType("app.infra.clients.supabase_client")

            class FakeSupabaseClient:
                def __init__(self):
                    self.admin = MagicMock()
                    self.db = self.admin

            fake_supa.SupabaseClient = FakeSupabaseClient
            sys.modules["app.infra.clients.supabase_client"] = fake_supa

    if "pydantic" not in sys.modules:
        fake_pydantic = types.ModuleType("pydantic")

        class FakeBaseModel:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        def fake_field(default=None, **kwargs):
            return default

        fake_pydantic.BaseModel = FakeBaseModel
        fake_pydantic.Field = fake_field
        sys.modules["pydantic"] = fake_pydantic

    if "pydantic_settings" not in sys.modules:
        fake_ps = types.ModuleType("pydantic_settings")
        fake_ps.BaseSettings = object
        fake_ps.SettingsConfigDict = lambda **kwargs: {}
        sys.modules["pydantic_settings"] = fake_ps

    if "app.services.documents.document_generation.document_generator" not in sys.modules:
        try:
            import app.services.documents.document_generation.document_generator  # noqa: F401
        except Exception:
            fake_dg_pkg = types.ModuleType("app.services.documents.document_generation")
            fake_dg_mod = types.ModuleType("app.services.documents.document_generation.document_generator")
            fake_dg_mod.DocumentGenerator = MagicMock
            fake_dg_pkg.DocumentGenerator = MagicMock
            sys.modules["app.services.documents.document_generation"] = fake_dg_pkg
            sys.modules["app.services.documents.document_generation.document_generator"] = fake_dg_mod

    if "app.services.documents.document_processing.document_manager" not in sys.modules:
        try:
            import app.services.documents.document_processing.document_manager  # noqa: F401
        except Exception:
            fake_dm_mod = types.ModuleType("app.services.documents.document_processing.document_manager")
            fake_dm_mod.DocumentManager = MagicMock
            fake_cp_mod = types.ModuleType("app.services.documents.document_processing.chunk_processor")
            fake_cp_mod.needs_chunking = lambda text: False
            sys.modules["app.services.documents.document_processing.document_manager"] = fake_dm_mod
            sys.modules["app.services.documents.document_processing.chunk_processor"] = fake_cp_mod

    if "app.services.chat.storage_service" not in sys.modules:
        try:
            import app.services.chat.storage_service  # noqa: F401
        except Exception:
            fake_storage = types.ModuleType("app.services.chat.storage_service")
            fake_storage.upload_file_to_supabase = AsyncMock(return_value=None)
            sys.modules["app.services.chat.storage_service"] = fake_storage


_install_test_stubs()

import httpx  # noqa: E402
from app.rag.external_rag_repository import (  # noqa: E402
    ExternalRagConfig,
    ExternalRagRepository,
    sanitize_endpoint_url,
)
from app.rag.external_rag_service import fetch_external_rag_context  # noqa: E402


class TestExternalRagRepository(unittest.IsolatedAsyncioTestCase):
    async def test_rest_mode_reads_and_normalizes_without_storing(self):
        fake_http = MagicMock()
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = {
            "results": [
                {
                    "content": "Política de reembolsos vigente.",
                    "similarity": 0.89,
                    "source": "politica_reembolsos.pdf",
                    "metadata": {"section_title": "Devoluciones"},
                },
                {
                    "content": "Fragmento irrelevante",
                    "similarity": 0.20,
                    "source": "ruido.pdf",
                },
            ]
        }
        fake_http.post = AsyncMock(return_value=fake_response)

        repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="crm_externo",
                url="https://rag.externo.local/api/search?token=secret123",
                api_key="ext-key-123",
                mode="rest",
                top_k=3,
                min_similarity=0.55,
            ),
            http_client=fake_http,
        )

        result = await repo.search(
            "¿Cómo funciona el reembolso?",
            access_context={"campaign_id": "camp-1", "user_id": "u-privado"},
        )

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["project"], "crm_externo")
        self.assertEqual(result["endpoint"], "https://rag.externo.local/api/search")
        self.assertEqual(len(result["chunks"]), 1)
        self.assertEqual(result["chunks"][0]["source_id"], "politica_reembolsos.pdf")
        self.assertEqual(result["chunks"][0]["content"], "Política de reembolsos vigente.")

        sent_kwargs = fake_http.post.call_args.kwargs
        self.assertEqual(sent_kwargs["headers"]["Authorization"], "Bearer ext-key-123")
        self.assertEqual(sent_kwargs["json"]["query"], "¿Cómo funciona el reembolso?")
        self.assertEqual(sent_kwargs["json"]["context"], {"campaign_id": "camp-1"})

    async def test_pgvector_rpc_mode_sends_embedding_and_supabase_apikey(self):
        fake_http = MagicMock()
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = [
            {
                "id": "doc-99",
                "content": "Manual técnico en pgvector externo.",
                "similarity": 0.84,
                "metadata": {"source": "manual_pgvector.md"},
            }
        ]
        fake_http.post = AsyncMock(return_value=fake_response)
        embed_fn = AsyncMock(return_value=[0.5, 0.6, 0.7])

        repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="proyecto_pgvector",
                url="https://otro.supabase.co/rest/v1/rpc/match_rag_chunks",
                api_key="sb-secret",
                mode="pgvector_rpc",
                top_k=4,
                min_similarity=0.6,
            ),
            http_client=fake_http,
            embed_fn=embed_fn,
        )

        # Reutiliza query_embedding si ya viene calculado
        result = await repo.search(
            "manual técnico",
            query_embedding=[0.9, 0.1, 0.2],
        )

        embed_fn.assert_not_awaited()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["chunks"][0]["source_id"], "manual_pgvector.md")

        sent_kwargs = fake_http.post.call_args.kwargs
        self.assertEqual(sent_kwargs["headers"]["apikey"], "sb-secret")
        self.assertEqual(sent_kwargs["json"]["query_embedding"], [0.9, 0.1, 0.2])
        self.assertEqual(sent_kwargs["json"]["match_count"], 4)

    async def test_timeout_degrades_gracefully(self):
        fake_http = MagicMock()
        fake_http.post = AsyncMock(side_effect=httpx.TimeoutException("timed out"))

        repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="proyecto_lento",
                url="https://rag.externo.local/search",
            ),
            http_client=fake_http,
        )

        result = await repo.search("consulta con timeout")

        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["chunks"], [])
        self.assertIn("timed out", result["error"])

    def test_sanitize_endpoint_url_strips_query_and_userinfo(self):
        cleaned = sanitize_endpoint_url("https://user:pass@rag.externo.local:8443/api/search?api_key=123#frag")
        self.assertEqual(cleaned, "https://rag.externo.local:8443/api/search")

    async def test_forward_auth_sends_user_supabase_bearer_token(self):
        fake_http = MagicMock()
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = {
            "results": [{"content": "Término y condición.", "source": "tyc.pdf"}]
        }
        fake_http.post = AsyncMock(return_value=fake_response)

        repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="tyc",
                url="http://172.29.32.1:3000/api/tyc/knowledge/consult",
                forward_auth=True,
                mode="rest",
            ),
            http_client=fake_http,
        )

        result = await repo.search(
            "¿Qué dicen los términos y condiciones?",
            auth_token="eyJ-supabase-jwt",
        )

        self.assertEqual(result["status"], "success")
        sent_headers = fake_http.post.call_args.kwargs["headers"]
        self.assertEqual(sent_headers["Authorization"], "Bearer eyJ-supabase-jwt")

    async def test_tyc_sources_excerpt_response_format(self):
        fake_http = MagicMock()
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = {
            "success": True,
            "state": "results",
            "count": 1,
            "sources": [
                {
                    "documentId": 1,
                    "documentTitle": "Reglamento interno de trabajo",
                    "documentVersion": "1.0",
                    "chunkId": 25,
                    "chunkIndex": 4,
                    "excerpt": "Fragmento documental recuperado.",
                    "similarity": 0.85,
                }
            ],
        }
        fake_http.post = AsyncMock(return_value=fake_response)

        repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="tyc",
                url="http://172.29.32.1:3000/api/tyc/knowledge/consult",
                forward_auth=True,
                mode="rest_query",
                min_similarity=0.55,
            ),
            http_client=fake_http,
        )

        result = await repo.search(
            "reglamento interno",
            access_context={"campaign_id": "camp-1"},
            auth_token="jwt-123",
        )

        self.assertEqual(result["status"], "success")
        self.assertEqual(len(result["chunks"]), 1)
        sent_payload = fake_http.post.call_args.kwargs["json"]
        self.assertEqual(sent_payload, {"query": "reglamento interno"})
        chunk = result["chunks"][0]
        self.assertEqual(chunk["source_id"], "Reglamento interno de trabajo")
        self.assertEqual(chunk["content"], "Fragmento documental recuperado.")
        self.assertEqual(chunk["similarity"], 0.85)
        self.assertEqual(chunk["metadata"]["document_version"], "1.0")
        self.assertEqual(chunk["metadata"]["chunk_id"], 25)


class TestExternalRagServiceAndAudit(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_external_rag_context_formats_and_writes_audit_log(self):
        fake_http = MagicMock()
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = [
            {
                "content": "Dato clave del otro proyecto.",
                "similarity": 0.91,
                "source_id": "guia_externa.pdf",
                "metadata": {"section_title": "Tarifas"},
            }
        ]
        fake_http.post = AsyncMock(return_value=fake_response)

        repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="proyecto_b",
                url="https://proyecto-b.local/rest/v1/rpc/match_docs",
                mode="pgvector_rpc",
            ),
            http_client=fake_http,
            embed_fn=AsyncMock(return_value=[0.1, 0.2]),
        )

        inserted_rows = []
        fake_supabase = MagicMock()

        def fake_table(name):
            tbl = MagicMock()

            def fake_insert(payload):
                inserted_rows.append((name, payload))
                exec_mock = MagicMock()
                exec_mock.execute.return_value = MagicMock(data=[payload])
                return exec_mock

            tbl.insert = fake_insert
            return tbl

        fake_supabase.table = fake_table

        context_text, info = await fetch_external_rag_context(
            "¿Cuál es la tarifa en proyecto B?",
            external_rag_repository=repo,
            user_id="11111111-1111-1111-1111-111111111111",
            session_id="22222222-2222-2222-2222-222222222222",
            campaign_id="camp-9",
            channel="chat",
            audit_supabase=fake_supabase,
            await_audit=True,
        )

        self.assertTrue(info["used"])
        self.assertEqual(info["sources"], ["guia_externa.pdf"])
        self.assertIn("CONTEXTO RAG EXTERNO (solo lectura — proyecto: proyecto_b)", context_text)
        self.assertIn("Dato clave del otro proyecto.", context_text)

        self.assertEqual(len(inserted_rows), 1)
        table_name, audit_payload = inserted_rows[0]
        self.assertEqual(table_name, "audit_logs")
        self.assertEqual(audit_payload["action"], "external_rag_read")
        self.assertEqual(audit_payload["entity_type"], "external_rag")
        self.assertEqual(audit_payload["metadata"]["source_project"], "proyecto_b")
        self.assertEqual(audit_payload["metadata"]["chunks_count"], 1)
        self.assertFalse(audit_payload["metadata"]["stored_in_olivia_rag"])
        # Verifica que no se almacena el contenido de los chunks en audit_logs
        self.assertNotIn("Dato clave del otro proyecto.", str(audit_payload))

    async def test_fetch_external_rag_context_skips_generic_chat(self):
        fake_repo = MagicMock()
        fake_repo.is_configured.return_value = True
        fake_repo.search = AsyncMock()

        context_text, info = await fetch_external_rag_context(
            "hola",
            external_rag_repository=fake_repo,
        )

        self.assertEqual(context_text, "")
        self.assertFalse(info["used"])
        fake_repo.search.assert_not_awaited()


class TestParallelChatServiceIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_process_chat_queries_both_rags_in_parallel_without_storing_external(self):
        from app.services.chat.chat_service import process_chat

        olivia_rag = MagicMock()
        olivia_rag.search = AsyncMock(
            return_value=[
                {
                    "content": "Contexto interno de OlivIA.",
                    "similarity": 0.88,
                    "source_id": "olivia_doc.pdf",
                    "metadata": {},
                }
            ]
        )
        olivia_rag.replace_chunks = AsyncMock()

        fake_http = MagicMock()
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = {
            "results": [
                {
                    "content": "Contexto externo del otro proyecto.",
                    "similarity": 0.85,
                    "source_id": "externo_doc.pdf",
                }
            ]
        }
        fake_http.post = AsyncMock(return_value=fake_response)

        ext_repo = ExternalRagRepository(
            ExternalRagConfig(
                enabled=True,
                name="proyecto_externo",
                url="https://externo.local/rag/search",
                mode="rest",
            ),
            http_client=fake_http,
        )

        memory_repo = MagicMock()
        memory_repo.create_session = AsyncMock()
        memory_repo.get_session = AsyncMock(return_value={"user_id": "11111111-1111-1111-1111-111111111111"})
        memory_repo.get_messages = AsyncMock(return_value=[])
        memory_repo.save_messages = AsyncMock()
        memory_repo.start_stream = AsyncMock()
        memory_repo.should_stop_stream = AsyncMock(return_value=False)
        memory_repo.cleanup_stream = AsyncMock()

        captured_messages = []

        async def fake_stream(model_messages, model_key, **kwargs):
            captured_messages.extend(model_messages)
            yield "Respuesta combinada basada en ambos contextos."

        llm_provider = MagicMock()
        llm_provider.generate_stream = fake_stream

        req = SimpleNamespace(
            message="Analiza la información de ambos proyectos",
            session_id="22222222-2222-2222-2222-222222222222",
            user_role="default",
            functional_role=None,
            extracted_context=None,
            attachment_type=None,
            attachment_name=None,
            skill_prompt=None,
            use_external_rag=True,
        )

        stream, _model, _sid, rag_info = await process_chat(
            req,
            llm_provider,
            memory_repo,
            user_id="11111111-1111-1111-1111-111111111111",
            rag_repository=olivia_rag,
            external_rag_repository=ext_repo,
        )
        chunks = [c async for c in stream]

        self.assertTrue(chunks)
        olivia_rag.replace_chunks.assert_not_awaited()
        self.assertTrue(rag_info["used"])
        self.assertEqual(rag_info["olivia_rag"]["sources"], ["olivia_doc.pdf"])
        self.assertEqual(rag_info["external_rag"]["sources"], ["externo_doc.pdf"])
        self.assertIn("external:proyecto_externo:externo_doc.pdf", rag_info["sources"])

        final_prompt = captured_messages[-1].content
        self.assertIn("Contexto interno de OlivIA.", final_prompt)
        self.assertIn("Contexto externo del otro proyecto.", final_prompt)

        # Verifica que el historial persistido no almacena los fragmentos del RAG externo
        saved_messages = memory_repo.save_messages.call_args.args[1]
        self.assertNotIn("Contexto externo del otro proyecto.", saved_messages[0]["content"])

    async def test_process_chat_respects_use_external_rag_false(self):
        from app.services.chat.chat_service import process_chat

        olivia_rag = MagicMock()
        olivia_rag.search = AsyncMock(return_value=[])
        ext_repo = MagicMock()
        ext_repo.is_configured.return_value = True
        ext_repo.search = AsyncMock()

        memory_repo = MagicMock()
        memory_repo.create_session = AsyncMock()
        memory_repo.get_session = AsyncMock(return_value={"user_id": "11111111-1111-1111-1111-111111111111"})
        memory_repo.get_messages = AsyncMock(return_value=[])
        memory_repo.save_messages = AsyncMock()
        memory_repo.start_stream = AsyncMock()
        memory_repo.should_stop_stream = AsyncMock(return_value=False)
        memory_repo.cleanup_stream = AsyncMock()

        async def fake_stream(model_messages, model_key, **kwargs):
            yield "Ok."

        llm_provider = MagicMock()
        llm_provider.generate_stream = fake_stream

        req = SimpleNamespace(
            message="Analiza la información",
            session_id="22222222-2222-2222-2222-222222222222",
            user_role="default",
            functional_role=None,
            extracted_context=None,
            attachment_type=None,
            attachment_name=None,
            skill_prompt=None,
            use_external_rag=False,
        )

        stream, _model, _sid, rag_info = await process_chat(
            req,
            llm_provider,
            memory_repo,
            user_id="11111111-1111-1111-1111-111111111111",
            rag_repository=olivia_rag,
            external_rag_repository=ext_repo,
        )
        _ = [c async for c in stream]

        ext_repo.search.assert_not_awaited()
        self.assertFalse(rag_info["external_rag"]["used"])


if __name__ == "__main__":
    unittest.main()
