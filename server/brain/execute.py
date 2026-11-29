"""execute(): run skill Steps through run_steps (announce -> act -> verify -> dismiss a known popup once -> log)."""
from collections.abc import Awaitable, Callable

from ..devices.base import DeviceDriver
from .skills.base import Step, StepsResult, run_steps

Speak = Callable[[str], Awaitable[None]]


async def execute(steps: list[Step], dev: DeviceDriver, sid: str, speak: Speak, channel: str | None = None) -> StepsResult:
    return await run_steps(steps, dev, sid, speak, channel or dev.device_id)
