from typing import Any

from server.core.models import Session


class MemorySessionStore:
    """Used when REDIS_URL is unset or Redis is unreachable."""

    kind = "memory"

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    async def get(self, session_id: str) -> Session | None:
        raw = self._data.get(session_id)
        return Session.model_validate_json(raw) if raw else None

    async def save(self, session: Session) -> None:
        self._data[session.id] = session.model_dump_json()

    async def update(self, session_id: str, **fields: Any) -> Session:
        current = await self.get(session_id) or Session(id=session_id)
        updated = current.model_copy(update=fields)
        await self.save(updated)
        return updated

    async def delete(self, session_id: str) -> None:
        self._data.pop(session_id, None)
