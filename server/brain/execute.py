"""execute(): run skill Steps. Uses the teammate's run_steps once it exists; until then a local loop with the
same behaviour (announce -> act -> verify -> dismiss a known popup once -> log with screenshot)."""
import logging
from collections.abc import Awaitable, Callable

from ..devices.base import DeviceDriver, DeviceError
from ..events import log_step
from .runtime import runtime
from .skills.base import Step, StepsResult, run_steps
from .unexpected import PopupMemory, handle_unexpected_screen

log = logging.getLogger("execute")
Speak = Callable[[str], Awaitable[None]]


async def _local_run(steps: list[Step], dev: DeviceDriver, sid: str, speak: Speak, channel: str) -> StepsResult:
    memory = PopupMemory()
    screen = None
    for i, st in enumerate(steps):
        runtime.check(sid)
        await speak(st.say)
        ok, reason = False, ""
        for attempt in range(2):
            runtime.check(sid)
            try:
                await st.action(dev)
            except DeviceError as e:
                reason = str(e)
            screen = await dev.get_screen()
            if not reason and st.expect(screen):
                ok = True
                break
            fix = await handle_unexpected_screen(screen, dev, memory)
            if not fix.handled or attempt == 1:
                reason = reason or f"unexpected screen ({fix.kind})"
                break
            await log_step(channel, "", fix.action, "ok", session_id=sid)
            reason = ""
        png = None
        try:
            png = await dev.screenshot()
        except DeviceError:
            pass
        await log_step(channel, st.say, st.label, "ok" if ok else "fail", png, session_id=sid)
        if not ok:
            return StepsResult(ok=False, failed_step=i, reason=reason, last_screen=screen)
    return StepsResult(ok=True, last_screen=screen)


async def execute(steps: list[Step], dev: DeviceDriver, sid: str, speak: Speak, channel: str | None = None) -> StepsResult:
    try:
        return await run_steps(steps, dev, sid, speak)
    except NotImplementedError:
        return await _local_run(steps, dev, sid, speak, channel or dev.device_id)
