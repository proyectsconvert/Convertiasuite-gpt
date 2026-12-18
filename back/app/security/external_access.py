import asyncio
import unicodedata
from uuid import UUID

from fastapi import HTTPException


class AmbiguousCampaignNameError(Exception):
    pass


def normalize_campaign_name(name: str) -> str:
    normalized = unicodedata.normalize("NFKC", name).casefold()
    return " ".join(normalized.split())


def build_external_access_context(
    *,
    tenant_id: str | UUID,
    user_id: str | UUID,
    campaign_id: str | UUID | None,
    allowed_campaign_ids: list[str | UUID],
) -> dict[str, str | list[str]]:
    allowed_ids = {str(value): str(value) for value in allowed_campaign_ids}
    context: dict[str, str | list[str]] = {
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "allowed_campaign_ids": [],
    }

    if campaign_id is not None:
        requested_id = str(campaign_id)
        trusted_campaign_id = allowed_ids.get(requested_id)
        if trusted_campaign_id is None:
            raise HTTPException(
                status_code=403,
                detail="La API Key no tiene acceso a la campaña solicitada",
            )
        context["campaign_id"] = trusted_campaign_id
        context["allowed_campaign_ids"] = [trusted_campaign_id]

    return context


async def resolve_campaign_context_by_name(
    campaign_repository,
    campaign_name: str,
    *,
    allowed_campaign_ids: list[str | UUID],
    campaign_role: str = "bot_externo",
) -> dict | None:
    allowed_ids = list(dict.fromkeys(str(value) for value in allowed_campaign_ids))
    normalized_name = normalize_campaign_name(campaign_name)
    if not campaign_repository or not allowed_ids or not normalized_name:
        return None

    response = await asyncio.to_thread(
        lambda: (
            campaign_repository.supabase
            .table("campaigns")
            .select("campaign_id, campaign_name")
            .in_("campaign_id", allowed_ids)
            .eq("is_active", True)
            .execute()
        )
    )
    rows = getattr(response, "data", []) or []
    matches = [
        row
        for row in rows
        if normalize_campaign_name(str(row.get("campaign_name") or ""))
        == normalized_name
    ]
    if len(matches) > 1:
        raise AmbiguousCampaignNameError(campaign_name)
    if not matches:
        return None

    resolved_campaign_id = str(matches[0]["campaign_id"])
    if resolved_campaign_id not in allowed_ids:
        return None

    return await campaign_repository.get_campaign_context_by_id(
        resolved_campaign_id,
        campaign_role=campaign_role,
    )
