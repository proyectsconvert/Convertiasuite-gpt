import logging
from typing import Optional, List
from app.domain.interfaces.session_repository import ISessionRepository
from app.domain.interfaces.message_repository import IMessageRepository
from app.domain.interfaces.attachment_repository import IAttachmentRepository
from app.domain.interfaces.ai_generated_files import IAIGeneratedFilesRepository
from app.infra.repositories.supabase.memory_repository import SupabaseMemoryRepository
from app.infra.repositories.redis.cache_repository import RedisCacheRepository

logger = logging.getLogger(__name__)


class CompositeMemoryRepository(
    ISessionRepository,
    IMessageRepository,
    IAttachmentRepository,
    IAIGeneratedFilesRepository,
):
    def __init__(self, *, cache: RedisCacheRepository, db: SupabaseMemoryRepository):
        self.cache = cache
        self.db = db

    async def _cache_read(self, operation, *args, **kwargs):
        try:
            return await operation(*args, **kwargs)
        except Exception as exc:
            logger.warning("Redis cache read failed: %s", exc)
            return None

    async def _cache_write(self, operation, *args, **kwargs) -> None:
        try:
            await operation(*args, **kwargs)
        except Exception as exc:
            logger.warning("Redis cache write failed: %s", exc)

    async def start_stream(self, session_id: str) -> None:
        return await self.cache.start_stream(session_id)

    async def stop_stream(self, session_id: str) -> bool:
        return await self.cache.stop_stream(session_id)

    async def should_stop_stream(self, session_id: str) -> bool:
        return await self.cache.should_stop_stream(session_id)

    async def cleanup_stream(self, session_id: str) -> None:
        return await self.cache.cleanup_stream(session_id)

    # Session operations (delegate to Supabase)
    async def create_session(
        self, user_id: str, title: str, session_id: Optional[str] = None
    ) -> str:
        created_id = await self.db.create_session(user_id, title, session_id)
        await self._cache_write(
            self.cache.create_session,
            user_id,
            title,
            created_id,
        )
        return created_id

    async def get_session(self, session_id: str) -> Optional[dict]:
        cached = await self._cache_read(self.cache.get_session, session_id)
        if cached:
            normalized = dict(cached)
            normalized.setdefault("session_id", session_id)
            normalized.setdefault("id", session_id)
            return normalized

        session = await self.db.get_session(session_id)
        if session:
            await self._cache_write(
                self.cache.create_session,
                session.get("user_id", ""),
                session.get("title", ""),
                session_id,
            )
        return session

    async def get_session_list(
        self,
        user_id: str,
        limit: int = 20,
        cursor_updated_at: str | None = None,
        cursor_id: str | None = None,
    ) -> dict:
        return await self.db.get_session_list(
            user_id,
            limit=limit,
            cursor_updated_at=cursor_updated_at,
            cursor_id=cursor_id,
        )

    async def update_session(self, session_id: str, title: str) -> None:
        await self.db.update_session(session_id, title)
        await self._cache_write(self.cache.update_session, session_id, title)

    async def delete_session(self, user_id: str, session_id: str) -> None:
        await self.db.delete_session(user_id, session_id)
        await self._cache_write(self.cache.delete_session, user_id, session_id)

    # Message operations use Redis as a cache and Supabase as persistent storage
    async def get_messages(
        self, session_id: str, limit: int = 50
    ) -> Optional[List[dict]]:
        cached = await self._cache_read(
            self.cache.get_messages,
            session_id,
            limit,
        )
        if cached is not None:
            return cached

        messages = await self.db.get_messages(session_id, limit)
        if messages:
            await self._cache_write(
                self.cache.save_messages,
                session_id,
                messages,
            )
        return messages

    async def save_messages(self, session_id: str, messages: List[dict]) -> None:
        await self.db.save_messages(session_id, messages)
        await self._cache_write(
            self.cache.save_messages,
            session_id,
            messages,
        )

    async def get_context_window(self, session_id: str, window_size: int) -> List[dict]:
        cached = await self._cache_read(
            self.cache.get_context_window,
            session_id,
            window_size,
        )
        if cached:
            return cached

        messages = await self.db.get_context_window(session_id, window_size)
        if messages:
            await self._cache_write(
                self.cache.save_messages,
                session_id,
                messages,
            )
        return messages

    # Attachment operations (delegate to Supabase)
    async def save_attachment(
        self,
        session_id: str,
        storage_path: str,
        file_name: str,
        mime_type: Optional[str] = None,
        file_size: Optional[int] = None,
        extracted_text: Optional[str] = None,
    ) -> str:
        return await self.db.save_attachment(
            session_id,
            storage_path,
            file_name,
            mime_type,
            file_size,
            extracted_text,
        )

    async def get_attachments(self, session_id: str) -> List[dict]:
        return await self.db.get_attachments(session_id)

    # AI generated files
    async def save_ai_file(
        self,
        session_id: str,
        user_id: str,
        file_type: str,
        storage_path: str,
        file_name: str,
        metadata: Optional[dict] = None,
        expires_at: Optional[str] = None,
    ) -> str:
        return await self.db.save_ai_file(
            session_id,
            user_id,
            file_type,
            storage_path,
            file_name,
            metadata,
            expires_at,
        )

    async def get_ai_files(
        self,
        session_id: str,
        file_type: Optional[str] = None,
    ) -> List[dict]:
        return await self.db.get_ai_files(session_id, file_type)

    async def get_ai_file_by_id(
        self,
        file_id: str,
    ) -> Optional[dict]:
        return await self.db.get_ai_file_by_id(file_id)

    async def soft_delete_ai_file(
        self,
        file_id: str,
        user_id: str,
    ) -> bool:
        return await self.db.soft_delete_ai_file(file_id, user_id)
