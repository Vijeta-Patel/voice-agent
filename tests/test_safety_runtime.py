import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from server.core.events import bus
from server.core.runtime import Cancelled, runtime
from server.core.safety import cancel_all, wait_family_approval


def run(coro):
    return asyncio.run(coro)


def test_cancel_all_stops_task_and_runs_hooks_fast():
    async def go():
        hooks = []
        q = bus.subscribe("s1")

        async def long_task():
            while True:
                runtime.check("s1")
                await asyncio.sleep(0.05)

        task = runtime.attach_task("s1", asyncio.create_task(long_task()))
        runtime.on_cancel("s1", lambda: hooks.append("timer"))

        async def release():
            hooks.append("device")
        runtime.on_cancel("s1", release)
        await asyncio.sleep(0.1)
        t0 = time.monotonic()
        await cancel_all("s1")
        assert time.monotonic() - t0 < 1.0
        assert task.cancelled()
        assert hooks == ["timer", "device"]
        assert (await q.get())["state"] == "cancelled"
        with pytest.raises(Cancelled):
            runtime.check("s1")
        runtime.reset("s1")
        runtime.check("s1")
    run(go())


def test_family_approval_approve_reject_timeout_and_stop():
    async def go():
        async def press(sid, ok):
            await asyncio.sleep(0.05)
            assert runtime.resolve_approval(sid, ok)

        asyncio.create_task(press("a1", True))
        assert await wait_family_approval("a1", 2500, "MSEDCL", timeout=2) is True
        asyncio.create_task(press("a2", False))
        assert await wait_family_approval("a2", 2500, timeout=2) is False
        assert await wait_family_approval("a3", 2500, timeout=0.1) is False

        async def stop():
            await asyncio.sleep(0.05)
            await cancel_all("a4")
        asyncio.create_task(stop())
        assert await wait_family_approval("a4", 2500, timeout=2) is False
        runtime.reset("a4")
    run(go())


def test_approval_endpoint_404_when_nothing_pending():
    from server.main import app
    with TestClient(app) as c:
        assert c.post("/api/sessions/zz/approval", json={"approved": True}).status_code == 404
        assert c.post("/api/sessions/zz/stop").json() == {"ok": True}
    runtime.reset("zz")
