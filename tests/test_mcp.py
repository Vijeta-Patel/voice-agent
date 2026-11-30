import asyncio

from server.channels.mcp.server import mcp
from server.core.models import Screen, UIElement
from server.devices.base import FakeDriver
from server.devices.registry import registry


def call(name, **args):
    return asyncio.run(mcp.call_tool(name, args))


def text(res):
    return res[0].text


def setup_module():
    registry.register(FakeDriver("m-1", Screen(package="x", elements=[
        UIElement(id="n0", text="WhatsApp", bounds=(0, 0, 100, 100), clickable=True),
        UIElement(id="n1", text="Pay ₹500", bounds=(0, 200, 100, 300), clickable=True),
        UIElement(id="n2", text="", resource_id="upi_pin", bounds=(0, 400, 100, 500), editable=True, password=True),
    ])))


def teardown_module():
    registry.remove("m-1")


def test_tools_listed():
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert names >= {"list_devices", "get_screen", "tap", "type", "open_app", "screenshot", "scroll", "back", "home"}


def test_tap_and_payment_block():
    dev = registry.get("m-1")
    assert text(call("tap", device_id="m-1", element_id="n0")) == "ok"
    assert "Blocked" in text(call("tap", device_id="m-1", element_id="n1"))
    assert "Blocked" in text(call("tap", device_id="m-1", x=50, y=250))  # coordinates can't sneak past
    assert ("tap", "n0") in dev.calls and ("tap", "n1") not in dev.calls


def test_type_blocks_pin():
    assert "Blocked" in text(call("type", device_id="m-1", text="1234", element_id="n2"))
    assert not any(c[0] == "type" for c in registry.get("m-1").calls)
