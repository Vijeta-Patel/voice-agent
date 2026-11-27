"""M0 checks without Docker: starts with no env vars, no keys, no devices."""
from fastapi.testclient import TestClient

from server.main import app


def test_m0_endpoints(monkeypatch):
    for var in ("REDIS_URL", "LLM_API_KEY", "WISPR_API_KEY", "TWILIO_ACCOUNT_SID"):
        monkeypatch.delenv(var, raising=False)
    with TestClient(app) as c:
        assert c.get("/health").json() == {"status": "ok"}
        cfg = c.get("/api/config").json()
        assert cfg["wispr"] is False and cfg["llm"] is False and cfg["twilio"] is False
        assert isinstance(c.get("/api/devices").json(), list)
        page = c.get("/")
        assert page.status_code == 200 and "key not set" in page.text
        assert c.get("/api/devices/nope/screen").status_code == 404


def test_pairing_handshake():
    with TestClient(app) as c:
        code = c.post("/api/pair").json()["code"]
        with c.websocket_connect("/ws/device") as ws:
            ws.send_json({"type": "hello", "device_id": "phone-1", "pair_token": code, "model": "Pixel", "android": 14})
            ack = ws.receive_json()
            assert ack["ok"] is True and ack["device_id"] == "phone-1" and ack["device_token"]
        with c.websocket_connect("/ws/device") as ws:  # code is single-use
            ws.send_json({"type": "hello", "device_id": "phone-1", "pair_token": code})
            assert ws.receive_json()["ok"] is False
        with c.websocket_connect("/ws/device") as ws:  # reconnect with the device token
            ws.send_json({"type": "hello", "device_id": "phone-1", "device_token": ack["device_token"]})
            assert ws.receive_json()["ok"] is True
        with c.websocket_connect("/ws/device") as ws:  # token is bound to its device
            ws.send_json({"type": "hello", "device_id": "phone-2", "device_token": ack["device_token"]})
            assert ws.receive_json()["ok"] is False
