import asyncio

from server.core.events import bus
from server.devices.base import FakeDriver
from server.devices.registry import registry
from server.devices.stream import screen_stream


def test_stream_pushes_frames_and_stops_when_unwatched():
    async def go():
        registry.register(FakeDriver("fs-1"))
        q = bus.subscribe("fs-1")
        task = asyncio.create_task(screen_stream("fs-1", fps=20))
        ev = await asyncio.wait_for(q.get(), 1)
        assert ev["type"] == "screen" and ev["png_b64"]
        bus.unsubscribe("fs-1", q)
        await asyncio.wait_for(task, 1)  # ends by itself
        registry.remove("fs-1")
    asyncio.run(go())
