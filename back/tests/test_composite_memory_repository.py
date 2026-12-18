from unittest.mock import AsyncMock

import pytest

from app.infra.repositories.composite.composite_memory_repository import (
    CompositeMemoryRepository,
)


@pytest.fixture
def repositories():
    cache = AsyncMock()
    db = AsyncMock()
    repository = CompositeMemoryRepository(cache=cache, db=db)
    return repository, cache, db


@pytest.mark.asyncio
async def test_save_messages_persists_in_supabase_then_updates_cache(repositories):
    repository, cache, db = repositories

    await repository.save_messages("session-1", [{"role": "user", "content": "hola"}])

    db.save_messages.assert_awaited_once_with(
        "session-1",
        [{"role": "user", "content": "hola"}],
    )
    cache.save_messages.assert_awaited_once_with(
        "session-1",
        [{"role": "user", "content": "hola"}],
    )


@pytest.mark.asyncio
async def test_get_messages_returns_cache_hit_without_database_access(repositories):
    repository, cache, db = repositories
    cache.get_messages.return_value = [{"role": "assistant", "content": "ok"}]

    result = await repository.get_messages("session-1", 50)

    assert result == [{"role": "assistant", "content": "ok"}]
    db.get_messages.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_messages_loads_database_and_repopulates_cache_on_miss(repositories):
    repository, cache, db = repositories
    cache.get_messages.return_value = None
    db.get_messages.return_value = [{"role": "user", "content": "hola"}]

    result = await repository.get_messages("session-1", 50)

    assert result == [{"role": "user", "content": "hola"}]
    db.get_messages.assert_awaited_once_with("session-1", 50)
    cache.save_messages.assert_awaited_once_with(
        "session-1",
        [{"role": "user", "content": "hola"}],
    )


@pytest.mark.asyncio
async def test_redis_failure_does_not_break_database_read(repositories):
    repository, cache, db = repositories
    cache.get_messages.side_effect = RuntimeError("redis unavailable")
    db.get_messages.return_value = [{"role": "assistant", "content": "from cold"}]

    result = await repository.get_messages("session-1", 50)

    assert result == [{"role": "assistant", "content": "from cold"}]
    db.get_messages.assert_awaited_once_with("session-1", 50)
