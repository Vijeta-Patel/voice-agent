import logging
from typing import Any

from redis.asyncio import Redis

from server.core.models import Session
from server.session.memory import MemorySessionStore

log = logging.getLogger("session")
TTL_SEC = 6 * 3600


class RedisSessionStore:
    kind = "redis"

    def __init__(self, url: str) -> None:
        self._r = Redis.from_url(url, decode_responses=True)

    async def ping(self) -> bool:
        try:
            return bool(await self._r.ping())
        except Exception:  # noqa: BLE001 - any connection problem means "not available"
            return False

    async def get(self, session_id: str) -> Session | None:
        raw = await self._r.get(f"session:{session_id}")
        return Session.model_validate_json(raw) if raw else None

    async def save(self, session: Session) -> None:
        await self._r.set(f"session:{session.id}", session.model_dump_json(), ex=TTL_SEC)

    async def update(self, session_id: str, **fields: Any) -> Session:
        current = await self.get(session_id) or Session(id=session_id)
        updated = current.model_copy(update=fields)
        await self.save(updated)
        return updated

    async def delete(self, session_id: str) -> None:
        await self._r.delete(f"session:{session_id}")


async def make_store(redis_url: str):
    """Redis if configured and reachable, otherwise in-memory. Never fails startup."""
    if redis_url:
        store = RedisSessionStore(redis_url)
        if await store.ping():
            return store
        log.warning("Redis at %s unreachable; using in-memory sessions", redis_url)
    return MemorySessionStore()
