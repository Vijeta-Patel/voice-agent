import asyncio

from server.agent.unexpected import (
    PopupMemory,
    classify_screen,
    handle_unexpected_screen,
)
from server.core.models import Screen, UIElement
from server.devices.base import FakeDriver


def scr(*els, pkg="com.app"):
    return Screen(package=pkg, elements=[UIElement(id=f"n{i}", **e) for i, e in enumerate(els)])


UPDATE = scr({"text": "Update available"}, {"text": "UPDATE", "clickable": True}, {"text": "Not now", "clickable": True})
PERM = scr({"text": "Allow Blinkit to access this device's location?"},
           {"text": "While using the app", "clickable": True}, {"text": "Don't allow", "clickable": True},
           pkg="com.google.android.permissioncontroller")
LOGIN = scr({"text": "Enter your mobile number"}, {"text": "Continue", "clickable": True})


def test_classify():
    assert classify_screen(UPDATE)[0] == "update" and classify_screen(UPDATE)[1].text == "Not now"
    assert classify_screen(PERM)[1].text == "While using the app"
    assert classify_screen(LOGIN)[0] == "login"
    assert classify_screen(scr({"text": "Home"}))[0] == "unknown"


def test_dismiss_once_then_escalate():
    dev, mem = FakeDriver(), PopupMemory()
    r = asyncio.run(handle_unexpected_screen(UPDATE, dev, mem))
    assert r.handled and ("tap", "n2") in dev.calls
    r2 = asyncio.run(handle_unexpected_screen(UPDATE, dev, mem))
    assert not r2.handled


def test_login_escalates_without_tapping():
    dev = FakeDriver()
    r = asyncio.run(handle_unexpected_screen(LOGIN, dev))
    assert not r.handled and r.kind == "login" and not any(c[0] == "tap" for c in dev.calls)
