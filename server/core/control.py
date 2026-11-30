"""Per-device control state shared by the dashboard, the voice page, calls and the planner.

- Which sessions are currently working on a device (so the dashboard's Stop halts all of them).
- Take over: while on, the agent pauses before its next action and the child drives the phone by hand.
"""
import asyncio
from collections import defaultdict

from server.core.runtime import runtime
from server.core.safety import cancel_all


class DeviceControl:
    def __init__(self) -> None:
        self._sessions: dict[str, set[str]] = defaultdict(set)
        self._running: dict[str, asyncio.Event] = {}

    # ---- sessions ----
    def bind(self, device_id: str, sid: str) -> None:
        self._sessions[device_id].add(sid)

    def unbind(self, device_id: str, sid: str) -> None:
        self._sessions[device_id].discard(sid)

    def sessions(self, device_id: str) -> list[str]:
        return sorted(self._sessions.get(device_id, ()))

    async def claim(self, device_id: str, sid: str) -> list[str]:
        """One task per phone: a new task stops every other session still working on this device."""
        others = [s for s in self.sessions(device_id) if s != sid]
        for other in others:
            await cancel_all(other, device_id)
            runtime.reset(other)
            self.unbind(device_id, other)
        self.bind(device_id, sid)
        return others

    async def stop_device(self, device_id: str) -> list[str]:
        """Dashboard Stop: cancel every session on this device. Each can start again afterwards."""
        sids = self.sessions(device_id)
        for sid in sids:
            await cancel_all(sid, device_id)
            runtime.reset(sid)
        return sids

    def resolve_approvals(self, device_id: str, approved: bool, sid: str = "") -> int:
        """Dashboard Approve/Reject. With a session id only that one; otherwise every pending one on the device."""
        targets = [sid] if sid else self.sessions(device_id)
        return sum(runtime.resolve_approval(s, approved) for s in targets)

    # ---- take over ----
    def _event(self, device_id: str) -> asyncio.Event:
        ev = self._running.get(device_id)
        if ev is None:
            ev = self._running[device_id] = asyncio.Event()
            ev.set()
        return ev

    def set_takeover(self, device_id: str, on: bool) -> None:
        ev = self._event(device_id)
        ev.clear() if on else ev.set()

    def is_takeover(self, device_id: str) -> bool:
        return not self._event(device_id).is_set()

    async def wait_if_paused(self, device_id: str) -> None:
        await self._event(device_id).wait()


control = DeviceControl()
