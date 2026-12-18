import logging

from app.domain.interfaces.rag_repository import IRagRepository
from app.infra.clients.supabase_client import SupabaseClient

logger = logging.getLogger(__name__)


class SupabaseRagRepository(IRagRepository):
    def __init__(self, supabase_client: SupabaseClient):
        self.client = supabase_client
        self.table_name = "rag_chunks"

    @staticmethod
    def _filter_access(results: list[dict], access_context: dict | None = None) -> list[dict]:
        if not results:
            return []

        context = access_context or {}
        user_id = str(context.get("user_id") or "")
        tenant_id = str(context.get("tenant_id") or "")
        department_ids = {
            str(value)
            for value in (context.get("allowed_department_ids") or [])
            if value
        }
        if context.get("department_id"):
            department_ids.add(str(context["department_id"]))
        campaign_ids = {
            str(value)
            for value in (context.get("allowed_campaign_ids") or [])
            if value
        }
        if context.get("campaign_id"):
            campaign_ids.add(str(context["campaign_id"]))

        allowed = []
        for row in results:
            metadata = row.get("metadata") or {}
            scope = metadata.get("scope") or "private"

            row_tenant_id = metadata.get("tenant_id")
            if row_tenant_id and (
                not tenant_id or str(row_tenant_id) != tenant_id
            ):
                continue

            row_campaign_id = metadata.get("campaign_id")
            if row_campaign_id and str(row_campaign_id) not in campaign_ids:
                continue

            row_department_id = metadata.get("department_id")
            if row_department_id and str(row_department_id) not in department_ids:
                continue

            if scope == "public":
                allowed.append(row)
                continue

            if scope == "private":
                if user_id and str(metadata.get("user_id") or "") == user_id:
                    allowed.append(row)
                continue

            if scope == "department":
                if row_department_id and str(row_department_id) in department_ids:
                    allowed.append(row)
                continue

            if scope == "campaign":
                if row_campaign_id and str(row_campaign_id) in campaign_ids:
                    allowed.append(row)
                continue

            # fallback privado con owner
            if user_id and str(metadata.get("user_id") or "") == user_id:
                allowed.append(row)

        return allowed

    async def get_pending_sources(self) -> list[dict]:
        try:
            response = self.client.db.rpc("get_pending_rag_sources", {}).execute()
            return response.data or []
        except Exception as e:
            logger.error("Error fetching pending RAG sources: %s", str(e))
            return []

    async def replace_chunks(
        self,
        source_id: str,
        chunks: list[tuple[str, dict, list[float]]],
        source_updated_at: str,
    ) -> None:
        try:
            self.client.db.table(self.table_name).delete().eq(
                "source_id", source_id
            ).execute()

            rows = [
                {
                    "source_id": source_id,
                    "chunk_index": i,
                    "content": text,
                    "metadata": metadata,
                    "embedding": embedding,
                    "source_updated_at": source_updated_at,
                }
                for i, (text, metadata, embedding) in enumerate(chunks)
            ]

            if rows:
                self.client.db.table(self.table_name).insert(rows).execute()

            logger.info("RAG chunks replaced source_id=%s count=%d", source_id, len(rows))

        except Exception as e:
            logger.error("Error replacing RAG chunks source_id=%s error=%s", source_id, str(e))
            raise

    async def search(
        self,
        query_embedding: list[float],
        k: int = 5,
        access_context: dict | None = None,
    ) -> list[dict]:
        try:
            response = self.client.db.rpc(
                "match_rag_chunks",
                {"query_embedding": query_embedding, "match_count": k},
            ).execute()
            rows = response.data or []
            return self._filter_access(rows, access_context)
        except Exception as e:
            logger.error("Error searching RAG chunks: %s", str(e))
            return []