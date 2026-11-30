"""EventBus: per-channel fan-out to dashboards, phone captions and logs. Plus the step log."""
import asyncio
import base64
import logging
from collections import defaultdict, deque
from typing import Any

from pydantic import BaseModel

from server.core.models import StepEvent

log = logging.getLogger("events")


class EventBus:
    def __init__(self, history: int = 200) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._history: dict[str, deque] = defaultdict(lambda: deque(maxlen=history))

    async def publish(self, channel: str, event: BaseModel | dict[str, Any]) -> None:
        data = event.model_dump() if isinstance(event, BaseModel) else event
        if data.get("type") != "screen":  # screenshots are not kept in history
            self._history[channel].append(data)
        for q in list(self._subs[channel]):
            if q.full():
                q.get_nowait()  # drop the oldest; a slow dashboard must not block the agent
            q.put_nowait(data)

    def subscribe(self, channel: str, maxsize: int = 100) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._subs[channel].add(q)
        return q

    def unsubscribe(self, channel: str, q: asyncio.Queue) -> None:
        self._subs[channel].discard(q)

    def subscriber_count(self, channel: str) -> int:
        return len(self._subs.get(channel, ()))

    def history(self, channel: str) -> list[dict]:
        return list(self._history[channel])


bus = EventBus()


async def log_step(
    channel: str,
    say: str,
    action: str,
    result: str = "ok",
    png: bytes | None = None,
    session_id: str = "",
) -> StepEvent:
    """Every action is logged with a timestamp, a screenshot and its result (output rules)."""
    ev = StepEvent(
        session_id=session_id,
        say=say,
        action=action,
        result=result,  # type: ignore[arg-type]
        png_b64=base64.b64encode(png).decode() if png else None,
    )
    log.info("step %s | %s | %s | %s", channel, say, action, result)
    await bus.publish(channel, ev)
    return ev
