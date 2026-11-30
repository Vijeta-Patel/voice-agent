"""Step + run_steps. Skills (Vijeta) are lists of Steps; the planner uses the same announce -> act -> verify -> log cycle."""
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from server.core.events import log_step
from server.core.models import Screen
from server.devices.base import DeviceDriver, DeviceError

EXPECT_WAIT_SEC = 5.0
EXPECT_POLL_SEC = 0.7


@dataclass
class Step:
    say: str  # announced before acting (output rule)
    action: Callable[[DeviceDriver], Awaitable[None]]
    expect: Callable[[Screen], bool]  # verifies the NEXT screen
    label: str = ""  # short text for the step log, e.g. "tap Fetch Bill"


@dataclass
class StepsResult:
    ok: bool
    failed_step: int | None = None
    reason: str = ""
    last_screen: Screen | None = None


async def _screenshot(device: DeviceDriver) -> bytes | None:
    try:
        return await device.screenshot()
    except DeviceError:
        return None


async def run_steps(steps: list[Step], device: DeviceDriver, session_id: str, speak: Callable[[str], Awaitable[None]],
                    channel: str | None = None, memory=None) -> StepsResult:
    """For each step: check Stop -> speak(say) -> action -> get_screen -> expect -> log_step (with screenshot).
    A failed expect gets one try at handle_unexpected_screen (a known popup is dismissed once, then the step is
    retried); anything else stops here and the caller escalates."""
    from server.agent.unexpected import PopupMemory, handle_unexpected_screen
    from server.core.runtime import runtime

    ch = channel or device.device_id
    memory = memory if memory is not None else PopupMemory()
    screen: Screen | None = None
    for i, st in enumerate(steps):
        runtime.check(session_id)
        if st.say:
            await speak(st.say)
        ok, reason = False, ""
        for attempt in range(2):
            runtime.check(session_id)
            reason = ""
            try:
                await st.action(device)
            except DeviceError as e:
                reason = str(e)
            # Real apps show splash screens/spinners first: re-check for up to EXPECT_WAIT_SEC before giving up.
            deadline = asyncio.get_running_loop().time() + (EXPECT_WAIT_SEC if not reason else 0)
            while True:
                try:
                    screen = await device.get_screen()
                except DeviceError as e:
                    screen, reason = None, reason or str(e)
                    break
                if not reason and st.expect(screen):
                    ok = True
                    break
                if asyncio.get_running_loop().time() >= deadline:
                    break
                runtime.check(session_id)
                await asyncio.sleep(EXPECT_POLL_SEC)
            if ok or screen is None:
                break
            if attempt == 1:
                reason = reason or "screen did not change as expected"
                break
            fix = await handle_unexpected_screen(screen, device, memory)
            if not fix.handled:
                reason = reason or f"unexpected screen ({fix.kind})"
                break
            await log_step(ch, "", fix.action, "ok", await _screenshot(device), session_id=session_id)
        await log_step(ch, st.say, st.label, "ok" if ok else "fail", await _screenshot(device), session_id=session_id)
        if not ok:
            return StepsResult(ok=False, failed_step=i, reason=reason, last_screen=screen)
    return StepsResult(ok=True, last_screen=screen)
