from pathlib import Path

import pytest

from server.core.models import UIElement
from server.core.safety import PaymentBlocked, forbid_secret_entry, is_payment_action
from server.devices.adb_driver import AdbDriver, escape_input_text, list_adb_devices
from server.devices.base import DeviceDriver, DeviceError, FakeDriver
from server.devices.ui_tree import find_element, parse_ui_tree

XML = (Path(__file__).parent / "fixtures" / "launcher_dump.xml").read_text()


def test_parse_ui_tree_xml():
    s = parse_ui_tree(XML, "adb")
    assert s.package == "com.android.launcher3"
    assert (s.width, s.height) == (1080, 2400)
    texts = [e.text for e in s.elements]
    assert texts.count("WhatsApp") == 1
    assert all(e.id == f"n{i}" for i, e in enumerate(s.elements))
    # empty layout containers are dropped, editable/scrollable kept
    assert any(e.editable and e.desc == "Search apps" for e in s.elements)
    assert any(e.scrollable for e in s.elements)
    wa = find_element(s, "WhatsApp")
    assert wa.center == (150, 430)


def test_find_element_variants():
    s = parse_ui_tree(XML, "adb")
    assert find_element(s, "whatsapp").text == "WhatsApp"
    assert find_element(s, "youtub").text == "YouTube"  # partial
    assert find_element(s, "Blinkitt").text == "Blinkit"  # fuzzy
    assert find_element(s, "search apps").editable
    assert find_element(s, "n0") is s.elements[0]
    assert find_element(s, "Instagram") is None


def test_parse_ui_tree_app_json():
    s = parse_ui_tree({"package": "x", "elements": [{"id": "n0", "text": "Pay", "bounds": [0, 0, 10, 10]}]}, "app")
    assert s.elements[0].center == (5, 5)


def test_escape_input_text():
    assert escape_input_text("milk and bread") == "milk%sand%sbread"
    assert escape_input_text("a&b") == "a\\&b"


class FakeAdb:
    """Records adb invocations and returns canned output."""

    def __init__(self, responses: dict[str, bytes] | None = None):
        self.calls: list[list[str]] = []
        self.responses = responses or {}

    async def __call__(self, args):
        self.calls.append(args)
        joined = " ".join(args)
        for key, out in self.responses.items():
            if key in joined:
                return 0, out, b""
        return 0, b"", b""


@pytest.mark.asyncio
async def test_adb_driver_commands():
    runner = FakeAdb({
        "uiautomator dump": XML.encode(),
        "screencap": b"\x89PNG....",
        "pm list packages": b"package:com.whatsapp\npackage:com.grofers.customerapp\npackage:in.org.npci.upiapp\n",
    })
    d = AdbDriver("SERIAL1", runner=runner)
    assert isinstance(d, DeviceDriver)

    screen = await d.get_screen()
    assert find_element(screen, "YouTube")
    await d.tap("YouTube")
    assert runner.calls[-1][-4:] == ["input", "tap", "420", "430"]
    await d.tap((10, 20))
    assert runner.calls[-1][-2:] == ["10", "20"]
    await d.type("doodh bread")
    assert runner.calls[-1][-1] == "doodh%sbread"
    with pytest.raises(DeviceError):
        await d.type("दूध")
    await d.open_app("WhatsApp")
    assert "com.whatsapp" in runner.calls[-1]
    await d.open_app("upiapp")
    assert "in.org.npci.upiapp" in runner.calls[-1]
    await d.back()
    assert runner.calls[-1][-2:] == ["keyevent", "4"]
    await d.scroll("down")
    assert runner.calls[-1][-7:-5] == ["input", "swipe"]
    assert (await d.screenshot()).startswith(b"\x89PNG")
    assert runner.calls[0][:3] == ["adb", "-s", "SERIAL1"]


@pytest.mark.asyncio
async def test_adb_remote_server_and_device_list():
    runner = FakeAdb({"devices": b"List of devices attached\nABC123\tdevice\nlocalhost:5555\tdevice\nXYZ\toffline\n"})
    assert await list_adb_devices("host.docker.internal", 5037, runner=runner) == ["ABC123", "localhost:5555"]
    assert runner.calls[0][:5] == ["adb", "-H", "host.docker.internal", "-P", "5037"]


@pytest.mark.asyncio
async def test_fake_driver_matches_protocol():
    d = FakeDriver()
    assert isinstance(d, DeviceDriver)
    await d.tap("n0")
    assert d.calls == [("tap", "n0")]


def test_safety_payment_and_pin_detection():
    s = parse_ui_tree(XML, "adb")
    pin = find_element(s, "Enter UPI PIN")
    with pytest.raises(PaymentBlocked):
        forbid_secret_entry(pin)
    forbid_secret_entry(find_element(s, "Search apps"))  # no error
    assert is_payment_action(s, UIElement(id="x", text="Proceed to Pay"))
    assert is_payment_action(s, UIElement(id="x", text="Place Order"))
    assert not is_payment_action(s, UIElement(id="x", text="Add to cart"))
