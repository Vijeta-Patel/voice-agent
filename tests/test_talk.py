import asyncio

from fastapi.testclient import TestClient

from server.channels.talk.agent import TalkAgent
from server.core.models import Screen, UIElement
from server.devices.base import FakeDriver
from server.devices.registry import registry


class AppDriver(FakeDriver):
    async def open_app(self, n):
        await super().open_app(n)
        self.screen = Screen(package=n, elements=[UIElement(id="n0", text="Chats")])


def recv_until(ws, pred, n=30):
    seen = []
    for _ in range(n):
        m = ws.receive_json()
        seen.append(m)
        if pred(m):
            return seen
    raise AssertionError(seen)


def test_ws_open_app_and_stop():
    from server.main import app
    dev = AppDriver("talk-1")
    registry.register(dev)
    try:
        with TestClient(app) as c, c.websocket_connect("/ws/talk/talk-1") as ws:
            recv_until(ws, lambda m: m["type"] == "say")  # greeting
            ws.send_json({"type": "text", "text": "WhatsApp kholo"})
            seen = recv_until(ws, lambda m: m.get("state") == "IDLE")
            assert any(m["type"] == "say" and "WhatsApp khol" in m["text"] for m in seen)
            assert ("open_app", "com.whatsapp") in dev.calls
            ws.send_bytes(b"\0" * 40000)
            ws.send_json({"type": "mic_end"})
            assert "Speech-to-text key not set" in recv_until(ws, lambda m: m["type"] == "error")[-1]["text"]
            ws.send_json({"type": "text", "text": "ruko"})
            assert recv_until(ws, lambda m: m["type"] == "say")[-1]["text"].startswith("Theek hai, maine sab rok")
    finally:
        registry.remove("talk-1")


class BlinkitDriver(FakeDriver):
    """Every action lands on a screen that satisfies the next Blinkit step; cart screen shows the bill."""
    def __init__(self):
        super().__init__("bk", self._s("Search", "ADD", "View cart", "To pay ₹105", "UPI"))

    @staticmethod
    def _s(*texts):
        return Screen(package="com.grofers.customerapp", elements=[
            UIElement(id=f"n{i}", text=x, clickable=True, editable=x == "Search", bounds=(0, i * 100, 500, i * 100 + 90))
            for i, x in enumerate(texts)])


def test_order_edit_consent_flow():
    async def go():
        out = []

        async def send(m):
            out.append(m)
        dev = BlinkitDriver()
        a = TalkAgent(dev, send)
        await a.on_text("Blinkit se doodh aur bread mangao")
        await a.task
        assert a.session.state == "CART_REVIEW" and a.cart.total == 105
        await a.on_text("bread hata do")
        await a.task
        assert "bread" not in a.cart.lines
        await a.on_text("nahi")
        await a.task
        assert a.session.state == "IDLE" and not a.session.payment_attempted
        assert not any(c == ("tap", "n4") for c in dev.calls)
        # new order, then yes -> pays once, then asks the user to type their own PIN
        a.session.state = "IDLE"
        await a.on_text("doodh mangao")
        await a.task
        await a.on_text("haan")
        await a.task
        assert a.session.payment_attempted
        assert out[-2]["text"].startswith("Ab apna UPI PIN khud")
    asyncio.run(go())
