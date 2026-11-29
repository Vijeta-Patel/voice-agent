"""FastAPI app. Starts with zero env vars and zero devices (requirements.md R4/R5)."""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .brain.runtime import runtime
from .brain.safety import cancel_all
from .config import get_settings
from .devices.base import DeviceError
from .devices.registry import registry
from .devices.stream import streams
from .events import bus
from .mcp_server.server import mcp
from .session.redis_store import make_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")
DASHBOARD_DIR = Path(__file__).parent / "dashboard"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    app.state.sessions = await make_store(s.redis_url)
    await registry.refresh_adb()
    log.info(
        "started: sessions=%s llm=%s wispr=%s twilio=%s devices=%d",
        app.state.sessions.kind, s.llm_enabled, s.wispr_enabled, s.twilio_enabled, len(registry.list()),
    )
    yield


app = FastAPI(title="Voice Agent for Bharat", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/config")
async def api_config() -> dict:
    s = get_settings()
    return {
        "wispr": s.wispr_enabled,
        "llm": s.llm_enabled,
        "twilio": s.twilio_enabled,
        "redis": getattr(app.state, "sessions", None) is not None and app.state.sessions.kind == "redis",
        "redroid": len(s.redroid_list),
        "devices": len(registry.list()),
        "payment_approval_limit": s.payment_approval_limit,
    }


@app.get("/api/devices")
async def api_devices() -> list[dict]:
    await registry.refresh_adb()
    return registry.list()


def _device(device_id: str):
    dev = registry.get(device_id)
    if dev is None:
        raise HTTPException(404, f"device {device_id!r} not connected")
    return dev


@app.get("/api/devices/{device_id}/screen")
async def api_screen(device_id: str) -> dict:
    try:
        return (await _device(device_id).get_screen()).model_dump()
    except DeviceError as e:
        raise HTTPException(502, str(e)) from e


@app.get("/api/devices/{device_id}/screenshot")
async def api_screenshot(device_id: str) -> Response:
    try:
        return Response(await _device(device_id).screenshot(), media_type="image/png")
    except DeviceError as e:
        raise HTTPException(502, str(e)) from e


@app.post("/api/sessions/{session_id}/stop")
async def api_stop(session_id: str) -> dict:
    """Dashboard / voice page Stop button."""
    await cancel_all(session_id)
    return {"ok": True}


@app.post("/api/sessions/{session_id}/approval")
async def api_approval(session_id: str, body: dict) -> dict:
    """Dashboard Approve/Reject for a payment above PAYMENT_APPROVAL_LIMIT. Body: {"approved": true|false}."""
    if not runtime.resolve_approval(session_id, bool(body.get("approved"))):
        raise HTTPException(404, "no approval pending for this session")
    return {"ok": True}


@app.post("/api/pair")
async def api_pair() -> dict:
    """Dashboard shows this code; the companion app sends it in its `hello`."""
    return {"code": registry.new_pair_code()}


@app.websocket("/ws/device")
async def ws_device(ws: WebSocket) -> None:
    """Companion app connection (contract 7.3). Phase 1: pairing handshake.
    TODO(phase 2, Vijeta): wrap this socket in AppDriver and registry.register(it)."""
    await ws.accept()
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=15))
    except (asyncio.TimeoutError, json.JSONDecodeError, WebSocketDisconnect):
        await ws.close(code=1008)
        return
    device_id = str(hello.get("device_id", ""))
    # First connection: one-time pairing code. Reconnects: the device token issued at pairing.
    if hello.get("type") == "hello" and device_id and registry.check_device_token(device_id, str(hello.get("device_token", ""))):
        token = str(hello["device_token"])
    elif hello.get("type") == "hello" and device_id and registry.consume_pair_code(str(hello.get("pair_token", ""))):
        token = registry.issue_device_token(device_id)
    else:
        await ws.send_text(json.dumps({"type": "hello_ack", "ok": False, "error": "bad or expired pairing code"}))
        await ws.close(code=1008)
        return
    await ws.send_text(json.dumps({"type": "hello_ack", "ok": True, "device_id": device_id, "device_token": token}))
    log.info("companion app paired: %s (%s, Android %s)", device_id, hello.get("model"), hello.get("android"))
    try:
        while True:
            msg = await ws.receive_text()
            log.info("app %s -> %s", device_id, msg[:200])
    except WebSocketDisconnect:
        log.info("companion app disconnected: %s", device_id)


@app.websocket("/ws/dashboard/{channel}")
async def ws_dashboard(ws: WebSocket, channel: str) -> None:
    """Streams EventBus events for a device/session to the dashboard (contract 7.4)."""
    await ws.accept()
    for ev in bus.history(channel):
        await ws.send_json(ev)
    q = bus.subscribe(channel)
    streams.ensure(channel)  # channel == device_id -> live screen at ~1 fps
    try:
        while True:
            await ws.send_json(await q.get())
    except WebSocketDisconnect:
        pass
    finally:
        bus.unsubscribe(channel, q)


app.mount("/mcp", mcp.sse_app())  # MCP clients connect to /mcp/sse
app.mount("/static", StaticFiles(directory=DASHBOARD_DIR), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(DASHBOARD_DIR / "index.html")
