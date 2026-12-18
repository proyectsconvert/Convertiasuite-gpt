import unittest
from unittest.mock import MagicMock

from app.rag.supabase_rag_repository import SupabaseRagRepository


class TestRagAccessFiltering(unittest.IsolatedAsyncioTestCase):
    async def test_search_applies_access_filter_to_metadata(self):
        fake_client = MagicMock()
        fake_rpc = MagicMock()
        fake_rpc.return_value.execute.return_value = MagicMock(
            data=[
                {"content": "public", "metadata": {"scope": "public"}},
                {"content": "private owned", "metadata": {"scope": "private", "user_id": "u1"}},
                {"content": "department same", "metadata": {"scope": "department", "department_id": "dep1"}},
                {"content": "campaign same", "metadata": {"scope": "public", "campaign_id": "camp1"}},
                {"content": "private other", "metadata": {"scope": "private", "user_id": "u2"}},
                {"content": "department other", "metadata": {"scope": "department", "department_id": "dep2"}},
                {"content": "campaign other", "metadata": {"scope": "public", "campaign_id": "camp2"}},
                {"content": "campaign scope other", "metadata": {"scope": "campaign", "campaign_id": "camp2"}},
                {"content": "department spoof", "metadata": {"scope": "department", "department_id": "dep2"}},
                {"content": "tenant other", "metadata": {"scope": "public", "tenant_id": "tenant2"}},
            ]
        )
        fake_client.db.rpc = fake_rpc

        repo = SupabaseRagRepository(fake_client)
        results = await repo.search(
            [0.1, 0.2, 0.3],
            k=5,
            access_context={
                "user_id": "u1",
                "tenant_id": "tenant1",
                "department_id": "dep1",
                "campaign_id": "camp1",
                "allowed_campaign_ids": ["camp1"],
            },
        )

        self.assertEqual([r["content"] for r in results], [
            "public",
            "private owned",
            "department same",
            "campaign same",
        ])

    async def test_unscoped_access_only_returns_global_public_chunks(self):
        results = [
            {"content": "global", "metadata": {"scope": "public"}},
            {"content": "tenant", "metadata": {"scope": "public", "tenant_id": "tenant1"}},
            {"content": "campaign", "metadata": {"scope": "public", "campaign_id": "camp1"}},
            {"content": "department", "metadata": {"scope": "public", "department_id": "dep1"}},
            {"content": "private", "metadata": {"scope": "private", "user_id": "u1"}},
        ]

        filtered = SupabaseRagRepository._filter_access(results)

        self.assertEqual([row["content"] for row in filtered], ["global"])


if __name__ == "__main__":
    unittest.main()
