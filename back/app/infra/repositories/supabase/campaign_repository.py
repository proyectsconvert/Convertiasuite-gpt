import asyncio
import logging
import math

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.infra.clients.supabase_client import SupabaseClient


logger = logging.getLogger(__name__)

UTC = timezone.utc


class SupabaseCampaignRepository:

    def __init__(self, supabase_client: Optional[SupabaseClient] = None):
        self.client = supabase_client or SupabaseClient()

    @property
    def supabase(self):
        return self.client.db

    async def get_user_access_context(self, user_id: str) -> dict:
        context = {"user_id": user_id}

        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("employee_profiles")
                    .select("department_id")
                    .eq("user_id", user_id)
                    .limit(1)
                    .execute()
                )
            )

            rows = getattr(response, "data", []) or []

            if rows:
                context["department_id"] = rows[0].get("department_id")

        except Exception as exc:
            logger.warning(
                "[CampaignRepository] employee_profiles lookup failed "
                "user=%s error=%s",
                user_id,
                exc,
            )

        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("campaign_members")
                    .select("campaign_id")
                    .eq("user_id", user_id)
                    .eq("is_active", True)
                    .limit(1)
                    .execute()
                )
            )

            rows = getattr(response, "data", []) or []

            if rows:
                context["campaign_id"] = rows[0].get("campaign_id")

        except Exception as exc:
            logger.warning(
                "[CampaignRepository] campaign_members lookup failed "
                "user=%s error=%s",
                user_id,
                exc,
            )

        return context

    async def get_active_membership(
        self,
        user_id: str,
    ) -> Optional[dict]:

        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("campaign_members")
                    .select(
                        "campaign_id, campaign_role, "
                        "campaigns("
                        "campaign_name, "
                        "tracking_format, "
                        "pricing_config, "
                        "platform_config, "
                        "is_active"
                        ")"
                    )
                    .eq("user_id", user_id)
                    .eq("is_active", True)
                    .limit(1)
                    .execute()
                )
            )

            rows = getattr(response, "data", []) or []

            if not rows:
                return None

            row = rows[0]
            campaign = row.get("campaigns") or {}

            if not campaign.get("is_active", False):
                return None

            tracking_format = campaign.get("tracking_format") or {}
            pricing_config = campaign.get("pricing_config") or {}
            platform_config = campaign.get("platform_config") or {}
            campaign_id = row["campaign_id"]

            # Cargar skills activas de la campaña
            campaign_skills = await self.get_campaign_skills(campaign_id)

            return {
                "has_active_campaign": True,
                "campaign_id": campaign_id,
                "campaign_role": row["campaign_role"],
                "role": row["campaign_role"],
                "campaign_name": campaign.get("campaign_name"),
                "tracking_format": tracking_format,
                "pricing_config": pricing_config,
                "platform_config": platform_config,
                "campaign_skills": campaign_skills,
                "campaign_data": {
                    "tracking_format": tracking_format,
                    "platform_config": platform_config,
                    "pricing_config": pricing_config,
                },
            }

        except Exception as exc:
            logger.error(
                "[CampaignRepository] error consultando membresía "
                "user=%s: %s",
                user_id,
                exc,
                exc_info=True,
            )
            return None

    async def get_campaign_context_by_id(
        self,
        campaign_id: str,
        campaign_role: str = "bot_externo",
    ) -> Optional[dict]:
        """Obtiene el contexto completo (configuración + skills) de una campaña por ID."""
        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("campaigns")
                    .select(
                        "campaign_id, campaign_name, tracking_format, "
                        "pricing_config, platform_config, is_active"
                    )
                    .eq("campaign_id", campaign_id)
                    .limit(1)
                    .execute()
                )
            )

            rows = getattr(response, "data", []) or []
            if not rows:
                return None

            campaign = rows[0]
            if not campaign.get("is_active", False):
                return None

            tracking_format = campaign.get("tracking_format") or {}
            pricing_config = campaign.get("pricing_config") or {}
            platform_config = campaign.get("platform_config") or {}
            campaign_skills = await self.get_campaign_skills(campaign_id)

            return {
                "has_active_campaign": True,
                "campaign_id": campaign_id,
                "campaign_role": campaign_role,
                "role": campaign_role,
                "campaign_name": campaign.get("campaign_name"),
                "tracking_format": tracking_format,
                "pricing_config": pricing_config,
                "platform_config": platform_config,
                "campaign_skills": campaign_skills,
                "campaign_data": {
                    "tracking_format": tracking_format,
                    "platform_config": platform_config,
                    "pricing_config": pricing_config,
                },
            }

        except Exception as exc:
            logger.warning(
                "[CampaignRepository] error consultando campaña %s: %s",
                campaign_id,
                exc,
            )
            return None

    async def get_campaign_skills(self, campaign_id: str) -> list[dict]:
        """
        Obtiene las skills activas asignadas a una campaña.
        Se usan para construir el system prompt del agente.
        """
        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("campaign_skills")
                    .select("id, skill_id, custom_content, is_active")
                    .eq("campaign_id", campaign_id)
                    .eq("is_active", True)
                    .execute()
                )
            )
            return getattr(response, "data", []) or []

        except Exception as exc:
            logger.warning(
                "[CampaignRepository] error cargando skills "
                "campaign=%s: %s",
                campaign_id,
                exc,
            )
            return []

    async def log_agent_query(
        self,
        *,
        user_id: str,
        campaign_id: str,
        campaign_role: str,
        query_text: str,
        query_category: Optional[str],
        rag_used: bool,
        rag_sources: list,
        session_id: Optional[str] = None,
        message_id: Optional[str] = None,
        response_length: Optional[int] = None,
    ) -> None:

        try:
            record = {
                "user_id": user_id,
                "campaign_id": campaign_id,
                "campaign_role": campaign_role,
                "query_text": query_text,
                "query_category": query_category,
                "rag_used": rag_used,
                "rag_sources": rag_sources or [],
                "created_at": datetime.now(UTC).isoformat(),
            }

            if session_id:
                record["session_id"] = session_id

            if message_id:
                record["message_id"] = message_id

            if response_length is not None:
                record["response_length"] = response_length

            await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("agent_query_logs")
                    .insert(record)
                    .execute()
                )
            )

            logger.info(
                "[CampaignRepository] query logged "
                "user=%s campaign=%s category=%s",
                user_id,
                campaign_id,
                query_category,
            )

        except Exception as exc:
            logger.error(
                "[CampaignRepository] error registrando query "
                "user=%s campaign=%s: %s",
                user_id,
                campaign_id,
                exc,
                exc_info=True,
            )

    async def get_qa_summary(
        self,
        campaign_id: str,
        days: int = 30,
    ) -> Dict[str, Any]:
        """Calcula KPIs de consultas de una campaña."""

        cutoff = (
            datetime.now(UTC) - timedelta(days=days)
        ).isoformat()

        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("agent_query_logs")
                    .select(
                        "campaign_id, query_category, rag_used"
                    )
                    .eq("campaign_id", campaign_id)
                    .gte("created_at", cutoff)
                    .execute()
                )
            )

            logs = getattr(response, "data", []) or []
            total_queries = len(logs)

            if total_queries == 0:
                return {
                    "total_queries": 0,
                    "top_category": "N/A",
                    "most_active_campaign": "N/A",
                    "rag_rate": 0.0,
                }

            rag_count = sum(
                1
                for log in logs
                if log.get("rag_used") is True
            )

            rag_rate = round(
                (rag_count / total_queries) * 100,
                2,
            )

            category_counts: Dict[str, int] = {}

            for log in logs:
                category = log.get("query_category") or "Sin categoría"
                category_counts[category] = (
                    category_counts.get(category, 0) + 1
                )

            top_category = (
                max(
                    category_counts,
                    key=category_counts.get,
                )
                if category_counts
                else "N/A"
            )

            return {
                "total_queries": total_queries,
                "top_category": top_category,
                "most_active_campaign": campaign_id,
                "rag_rate": rag_rate,
            }

        except Exception as exc:
            logger.error(
                "[CampaignRepository] error calculando QA summary "
                "campaign=%s: %s",
                campaign_id,
                exc,
                exc_info=True,
            )

            return {
                "total_queries": 0,
                "top_category": "N/A",
                "most_active_campaign": "N/A",
                "rag_rate": 0.0,
            }

    async def get_category_distribution(
        self,
        campaign_id: str,
        days: int = 30,
    ) -> List[Dict[str, Any]]:
        """Obtiene la distribución porcentual de consultas por categoría."""

        cutoff = (
            datetime.now(UTC) - timedelta(days=days)
        ).isoformat()

        try:
            response = await asyncio.to_thread(
                lambda: (
                    self.supabase
                    .table("agent_query_logs")
                    .select("query_category")
                    .eq("campaign_id", campaign_id)
                    .gte("created_at", cutoff)
                    .execute()
                )
            )

            logs = getattr(response, "data", []) or []
            total = len(logs)

            if total == 0:
                return []

            counts: Dict[str, int] = {}

            for log in logs:
                category = log.get("query_category") or "Sin categoría"
                counts[category] = counts.get(category, 0) + 1

            return [
                {
                    "category": category,
                    "count": count,
                    "percentage": round(
                        (count / total) * 100,
                        2,
                    ),
                }
                for category, count in sorted(
                    counts.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            ]

        except Exception as exc:
            logger.error(
                "[CampaignRepository] error obteniendo distribución "
                "campaign=%s: %s",
                campaign_id,
                exc,
                exc_info=True,
            )
            return []

    async def get_top_querys(
        self,
        campaign_id: Optional[str] = None,
        days: int = 30,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:

        cutoff = (
            datetime.now(UTC) - timedelta(days=days)
        ).isoformat()

        try:
            query = (
                self.supabase
                .table("agent_query_logs")
                .select(
                    "query_text, query_category, campaign_id"
                )
                .gte("created_at", cutoff)
            )

            if campaign_id:
                query = query.eq("campaign_id", campaign_id)

            response = await asyncio.to_thread(
                query.execute
            )

            logs = getattr(response, "data", []) or []

            query_map: Dict[str, Dict[str, Any]] = {}

            for log in logs:
                query_text = (log.get("query_text") or "").strip()

                if not query_text:
                    continue

                if query_text not in query_map:
                    query_map[query_text] = {
                        "query_text": query_text,
                        "category": (
                            log.get("query_category")
                            or "Sin categoría"
                        ),
                        "campaign_id": (
                            log.get("campaign_id")
                            or "Sin campaña"
                        ),
                        "count": 0,
                    }

                query_map[query_text]["count"] += 1

            sorted_queries = sorted(
                query_map.values(),
                key=lambda item: item["count"],
                reverse=True,
            )

            return sorted_queries[:limit]

        except Exception as exc:
            logger.error(
                "[CampaignRepository] error obteniendo top queries "
                "campaign=%s: %s",
                campaign_id,
                exc,
                exc_info=True,
            )
            return []

    async def get_audit_log(
        self,
        campaign_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        category: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        page: int = 1,
        limit: int = 50,
    ) -> Dict[str, Any]:

        offset = (page - 1) * limit

        try:
            query = (
                self.supabase
                .table("agent_query_logs")
                .select(
                    "log_id, user_id, campaign_id, query_text, "
                    "query_category, rag_used, created_at, "
                    "profiles(full_name)",
                    count="exact",
                )
            )

            if campaign_id:
                query = query.eq("campaign_id", campaign_id)

            if agent_id:
                query = query.eq("user_id", agent_id)

            if category:
                query = query.eq("query_category", category)

            if date_from:
                query = query.gte(
                    "created_at",
                    date_from.isoformat(),
                )

            if date_to:
                query = query.lte(
                    "created_at",
                    date_to.isoformat(),
                )

            query = (
                query
                .order("created_at", desc=True)
                .range(offset, offset + limit - 1)
            )

            response = await asyncio.to_thread(
                query.execute
            )

            rows = getattr(response, "data", []) or []

            data = []

            for row in rows:
                profile = row.get("profiles") or {}

                data.append(
                    {
                        "log_id": row.get("log_id"),
                        "user_id": row.get("user_id"),
                        "campaign_id": row.get("campaign_id"),
                        "query_text": row.get("query_text"),
                        "query_category": row.get("query_category"),
                        "rag_used": row.get("rag_used"),
                        "created_at": row.get("created_at"),
                        "agent_name": profile.get("full_name"),
                    }
                )

            total_count = getattr(response, "count", 0) or 0

            total_pages = (
                math.ceil(total_count / limit)
                if limit > 0
                else 1
            )

            return {
                "items": data,
                "total": total_count,
                "page": page,
                "limit": limit,
                "total_pages": total_pages,
            }

        except Exception as exc:
            logger.error(
                "[CampaignRepository] error obteniendo audit log "
                "campaign=%s agent=%s: %s",
                campaign_id,
                agent_id,
                exc,
                exc_info=True,
            )

            return {
                "items": [],
                "total": 0,
                "page": page,
                "limit": limit,
                "total_pages": 0,
            }

    async def update_query_feedback(
        self, 
        log_id: str,
        user_id: str,
        rating: bool,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:

        res = self.supabase.table("agent_query_logs")\
         .update({
             "feedback_rating": rating,
             "feedback_notes": notes
         })\
        .eq("log_id", log_id)\
        .eq("user_id", user_id)\
        .execute()

        return{"status": "succes", "updated": len(res.data or [])}