"""DeviceDriver: the one interface every device implements (ADB, companion app). Contract 7.1."""
from typing import Literal, Protocol, runtime_checkable

from server.core.models import Bounds, Screen, UIElement

Direction = Literal["up", "down", "left", "right"]
Target = str | tuple[int, int]  # element id from the last Screen, or (x, y)


class DeviceError(RuntimeError):
    pass


@runtime_checkable
class DeviceDriver(Protocol):
    device_id: str
    kind: str  # "adb" | "app" | "fake"

    async def get_screen(self) -> Screen: ...
    async def screenshot(self) -> bytes: ...  # PNG
    async def tap(self, target: Target) -> None: ...
    async def type(self, text: str, target: str | None = None) -> None: ...
    async def scroll(self, direction: Direction) -> None: ...
    async def open_app(self, name_or_package: str) -> None: ...
    async def back(self) -> None: ...
    async def home(self) -> None: ...
    async def highlight(self, bounds: Bounds) -> None: ...


# Tiny valid 1x1 PNG so fakes return a real image.
_PNG_1x1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


class FakeDriver:
    """In-memory device for tests and for building against before a phone is ready."""

    kind = "fake"

    def __init__(self, device_id: str = "fake-1", screen: Screen | None = None) -> None:
        self.device_id = device_id
        self.screen = screen or Screen(
            package="com.android.launcher",
            width=1080,
            height=2400,
            elements=[
                UIElement(id="n0", text="WhatsApp", cls="TextView", bounds=(40, 200, 260, 420), clickable=True),
                UIElement(id="n1", text="Search", cls="EditText", bounds=(40, 80, 1040, 160), clickable=True, editable=True),
            ],
        )
        self.calls: list[tuple] = []

    async def get_screen(self) -> Screen:
        self.calls.append(("get_screen",))
        return self.screen

    async def screenshot(self) -> bytes:
        self.calls.append(("screenshot",))
        return _PNG_1x1

    async def tap(self, target: Target) -> None:
        self.calls.append(("tap", target))

    async def type(self, text: str, target: str | None = None) -> None:
        self.calls.append(("type", text, target))

    async def scroll(self, direction: Direction) -> None:
        self.calls.append(("scroll", direction))

    async def open_app(self, name_or_package: str) -> None:
        self.calls.append(("open_app", name_or_package))

    async def back(self) -> None:
        self.calls.append(("back",))

    async def home(self) -> None:
        self.calls.append(("home",))

    async def highlight(self, bounds: Bounds) -> None:
        self.calls.append(("highlight", bounds))
