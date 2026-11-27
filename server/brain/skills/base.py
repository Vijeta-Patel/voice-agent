"""Step + run_steps (contract, Phase 0). Implementation owner: teammate, Phase 2.
Skills (Vijeta) are lists of Steps; the planner uses the same announce -> act -> verify -> log cycle."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from ...devices.base import DeviceDriver
from ...models import Screen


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


async def run_steps(steps: list[Step], device: DeviceDriver, session_id: str, speak: Callable[[str], Awaitable[None]]) -> StepsResult:
    """For each step: speak(say) -> highlight -> action -> get_screen -> expect -> log_step.
    On a failed expect: try handle_unexpected_screen once, else stop and escalate. TODO(phase 2)."""
    raise NotImplementedError
