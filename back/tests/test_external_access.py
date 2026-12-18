import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException
from pydantic import ValidationError

from app.api.external.external import ExternalChatRequest
from app.security.external_access import (
    AmbiguousCampaignNameError,
    build_external_access_context,
    resolve_campaign_context_by_name,
)


class TestExternalAccessContext(unittest.IsolatedAsyncioTestCase):
    def test_build_context_uses_only_campaign_grants(self):
        context = build_external_access_context(
            tenant_id="tenant-1",
            user_id="user-1",
            campaign_id="campaign-1",
            allowed_campaign_ids=["campaign-1", "campaign-2"],
        )

        self.assertEqual(context["tenant_id"], "tenant-1")
        self.assertEqual(context["user_id"], "user-1")
        self.assertEqual(context["campaign_id"], "campaign-1")
        self.assertEqual(context["allowed_campaign_ids"], ["campaign-1"])
        self.assertNotIn("department_id", context)

    def test_ungranted_campaign_is_forbidden(self):
        with self.assertRaises(HTTPException) as raised:
            build_external_access_context(
                tenant_id="tenant-1",
                user_id="user-1",
                campaign_id="campaign-other",
                allowed_campaign_ids=["campaign-1"],
            )

        self.assertEqual(raised.exception.status_code, 403)

    def test_missing_campaign_does_not_grant_campaign_scopes(self):
        context = build_external_access_context(
            tenant_id="tenant-1",
            user_id="user-1",
            campaign_id=None,
            allowed_campaign_ids=["campaign-1"],
        )

        self.assertEqual(context["allowed_campaign_ids"], [])
        self.assertNotIn("campaign_id", context)

    def test_external_request_rejects_client_supplied_department(self):
        with self.assertRaises(ValidationError):
            ExternalChatRequest(
                end_user_id="client-1",
                message="question",
                department_id="department-other",
            )

    def test_external_request_accepts_campaign_name(self):
        request = ExternalChatRequest(
            end_user_id="client-1",
            message="question",
            campaign_name="Tigo",
        )

        self.assertEqual(request.campaign_name, "Tigo")
        self.assertIsNone(request.campaign_id)

    async def test_campaign_name_resolution_only_searches_granted_ids(self):
        repository = MagicMock()
        query = MagicMock()
        query.select.return_value = query
        query.in_.return_value = query
        query.eq.return_value = query
        query.execute.return_value = SimpleNamespace(
            data=[{"campaign_id": "olivia-1", "campaign_name": "  TIGO  "}]
        )
        repository.supabase = SimpleNamespace(
            table=MagicMock(return_value=query)
        )
        repository.get_campaign_context_by_id = AsyncMock(
            return_value={"campaign_id": "olivia-1"}
        )

        result = await resolve_campaign_context_by_name(
            repository,
            "Tigo",
            allowed_campaign_ids=["olivia-1"],
        )

        self.assertEqual(result, {"campaign_id": "olivia-1"})
        query.in_.assert_called_once_with("campaign_id", ["olivia-1"])
        repository.get_campaign_context_by_id.assert_awaited_once_with(
            "olivia-1",
            campaign_role="bot_externo",
        )

    async def test_duplicate_authorized_campaign_names_are_rejected(self):
        repository = MagicMock()
        query = MagicMock()
        query.select.return_value = query
        query.in_.return_value = query
        query.eq.return_value = query
        query.execute.return_value = SimpleNamespace(
            data=[
                {"campaign_id": "olivia-1", "campaign_name": "Tigo"},
                {"campaign_id": "olivia-2", "campaign_name": " TIGO "},
            ]
        )
        repository.supabase = SimpleNamespace(
            table=MagicMock(return_value=query)
        )
        repository.get_campaign_context_by_id = AsyncMock()

        with self.assertRaises(AmbiguousCampaignNameError):
            await resolve_campaign_context_by_name(
                repository,
                "tigo",
                allowed_campaign_ids=["olivia-1", "olivia-2"],
            )

        repository.get_campaign_context_by_id.assert_not_awaited()
