"""execute(): run skill Steps through run_steps (announce -> act -> verify -> dismiss a known popup once -> log)."""
from collections.abc import Awaitable, Callable

from ..devices.base import DeviceDriver
from .skills.base import Step, StepsResult, run_steps

Speak = Callable[[str], Awaitable[None]]


async def execute(steps: list[Step], dev: DeviceDriver, sid: str, speak: Speak, channel: str | None = None) -> StepsResult:
    from ..devices.adb_driver import AdbDriver
    if isinstance(dev, AdbDriver):  # a sleeping screen can't be read or tapped: wake it first
        try:
            await dev._shell("input", "keyevent", "KEYCODE_WAKEUP")
        except DeviceError:
            pass
    return await run_steps(steps, dev, sid, speak, channel or dev.device_id)
