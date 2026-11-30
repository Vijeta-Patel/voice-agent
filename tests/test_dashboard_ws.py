"""Dashboard websocket (contract 7.4): commands, Stop, Take over, manual taps, approvals, call simulator."""
import asyncio
import time

from fastapi.testclient import TestClient

from server.core.control import control
from server.core.models import Screen, UIElement
from server.devices.base import FakeDriver
from server.devices.registry import registry
from server.main import app


def recv_until(ws, pred, limit=60):
    for _ in range(limit):
        ev = ws.receive_json()
        if pred(ev):
            return ev
    raise AssertionError("event not received")


def test_open_app_command_without_llm_key(monkeypatch):
    dev = FakeDriver("dash-1")
    dev.screen = Screen(package="com.whatsapp", elements=[UIElement(id="n0", text="Chats")])
    with TestClient(app) as c:
        registry.register(dev)
        try:
            with c.websocket_connect("/ws/dashboard/dash-1") as ws:
                assert recv_until(ws, lambda e: e["type"] == "takeover")["on"] is False
                ws.send_json({"type": "command", "text": "WhatsApp kholo"})
                step = recv_until(ws, lambda e: e["type"] == "step")
                assert step["action"] == "open_app WhatsApp" and step["result"] == "ok" and step["png_b64"]
                assert ("open_app", "com.whatsapp") in dev.calls
                ws.send_json({"type": "command", "text": "YouTube pe bhajan search karo"})
                said = recv_until(ws, lambda e: e["type"] == "transcript" and e["who"] == "agent" and "LLM" in e["text"])
                assert "not set" in said["text"] or "set nahi" in said["text"]
        finally:
            registry.remove("dash-1")


def test_takeover_tap_blocks_payment_buttons_and_logs():
    dev = FakeDriver("dash-2")
    dev.screen = Screen(package="com.shop", elements=[
        UIElement(id="n0", text="Place order", clickable=True, bounds=(0, 0, 500, 100)),
        UIElement(id="n1", text="Milk", clickable=True, bounds=(0, 200, 500, 300))])
    with TestClient(app) as c:
        registry.register(dev)
        try:
            with c.websocket_connect("/ws/dashboard/dash-2") as ws:
                ws.send_json({"type": "tap", "x": 10, "y": 250})
                assert "Take over first" in recv_until(ws, lambda e: e["type"] == "notice")["text"]
                ws.send_json({"type": "takeover", "on": True})
                assert recv_until(ws, lambda e: e["type"] == "takeover")["on"] is True
                assert control.is_takeover("dash-2")
                ws.send_json({"type": "tap", "x": 10, "y": 50})
                assert "spoken yes" in recv_until(ws, lambda e: e["type"] == "notice")["text"]
                ws.send_json({"type": "tap", "x": 10, "y": 250})
                assert "manual tap (10,250) Milk" == recv_until(ws, lambda e: e["type"] == "step")["action"]
                assert ("tap", (10, 250)) in dev.calls and ("tap", (10, 50)) not in dev.calls
                ws.send_json({"type": "takeover", "on": False})
                recv_until(ws, lambda e: e["type"] == "takeover" and e["on"] is False)
        finally:
            registry.remove("dash-2")


def test_dashboard_stop_cancels_running_session_fast():
    from server.core.runtime import runtime
    dev = FakeDriver("dash-3")
    with TestClient(app) as c:
        registry.register(dev)
        try:
            with c.websocket_connect("/ws/dashboard/dash-3") as ws:
                control.bind("dash-3", "busy-1")
                started = {}

                async def forever():
                    while True:
                        runtime.check("busy-1")
                        await asyncio.sleep(0.02)

                async def start():
                    started["t"] = runtime.attach_task("busy-1", asyncio.create_task(forever()))

                c.portal.call(start)
                t0 = time.monotonic()
                ws.send_json({"type": "stop"})
                recv_until(ws, lambda e: e["type"] == "state" and e["state"] == "cancelled")
                assert time.monotonic() - t0 < 1.0
                c.portal.call(asyncio.sleep, 0.05)
                assert started["t"].done()
        finally:
            control.unbind("dash-3", "busy-1")
            registry.remove("dash-3")


def test_approve_from_dashboard_resolves_by_session_id():
    from server.core.runtime import runtime
    with TestClient(app) as c:
        fut = {}

        async def mk():
            fut["f"] = runtime.new_approval("appr-1")

        c.portal.call(mk)
        with c.websocket_connect("/ws/dashboard/calls") as ws:
            ws.send_json({"type": "approve", "session_id": "appr-1"})
            assert recv_until(ws, lambda e: e["type"] == "notice")["text"] == "approved"
        assert fut["f"].result() is True


def test_call_simulator_greets_and_asks_number():
    with TestClient(app) as c:
        with c.websocket_connect("/ws/callsim?lang=hi") as ws:
            assert ws.receive_json()["type"] == "session"
            assert "Namaste" in recv_until(ws, lambda e: e["type"] == "say")["text"]
            ws.send_json({"type": "text", "text": "bijli ka bill bharna hai"})
            assert "consumer number" in recv_until(ws, lambda e: e["type"] == "say")["text"]
            ws.send_json({"type": "hangup"})


def test_dashboard_page_and_assets():
    with TestClient(app) as c:
        page = c.get("/").text
        assert "key not set" in page and "/static/app.js" in page
        assert c.get("/static/app.js").status_code == 200 and c.get("/static/style.css").status_code == 200
        cfg = c.get("/api/config").json()
        assert cfg["vad"] in ("webrtcvad", "energy") and cfg["llm_provider"] == ""
