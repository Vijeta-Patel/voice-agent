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
from .brain.prompts import t
from .brain.safety import cancel_all
from .config import get_settings
from .devices.base import DeviceError
from .devices.registry import registry
from .devices.stream import streams
from .events import bus
from .mcp_server.server import mcp
from .voice.talk import TalkAgent
from .voice.wispr import FakeSTT, STTError, get_stt, pcm16_to_wav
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


@app.get("/talk")
async def talk_page() -> FileResponse:
    """Voice page (Flow 2): device picker, mic, captions, browser TTS, Stop."""
    return FileResponse(Path(__file__).parent / "voice" / "talk.html")


@app.websocket("/ws/talk/{device_id}")
async def ws_talk(ws: WebSocket, device_id: str) -> None:
    """Binary frames = PCM16 mono 16 kHz from the mic. JSON: {"type":"mic_end"} | {"type":"text","text":...}
    | {"type":"stop"} | {"type":"lang","lang":"hi"}. Server sends say/transcript/state/cart/error."""
    await ws.accept()
    dev = registry.get(device_id)
    if dev is None:
        await ws.send_json({"type": "error", "text": f"device {device_id} not connected"})
        await ws.close()
        return
    send_lock = asyncio.Lock()

    async def send(msg: dict) -> None:
        async with send_lock:
            await ws.send_json(msg)

    agent = TalkAgent(dev, send, lang=ws.query_params.get("lang", "hi"))
    stt = get_stt()
    audio = bytearray()
    pending: set[asyncio.Task] = set()

    async def transcribe(pcm: bytes) -> None:
        try:
            if isinstance(stt, FakeSTT):
                await send({"type": "error", "text": "Wispr key not set: type your request instead"})
                return
            res = await stt.transcribe(pcm16_to_wav(pcm), agent.session.lang)
            await agent.on_text(res.text)
        except STTError as e:
            log.warning("wispr: %s", e)
            await send({"type": "error", "text": "Could not hear that, please try again"})

    await agent.set_state("IDLE")
    await agent.say(t("greet", agent.session.lang))
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                audio.extend(msg["bytes"])
                if len(audio) > 16000 * 2 * 60:  # 60 s cap
                    del audio[: len(audio) - 16000 * 2 * 60]
                continue
            data = json.loads(msg.get("text") or "{}")
            kind = data.get("type")
            if kind == "mic_end":
                pcm, audio = bytes(audio), bytearray()
                if len(pcm) > 16000:  # ignore taps shorter than 0.5 s
                    tk = asyncio.create_task(transcribe(pcm))
                    pending.add(tk)
                    tk.add_done_callback(pending.discard)
            elif kind == "text":
                await agent.on_text(str(data.get("text", "")))
            elif kind == "stop":
                await agent.stop()
            elif kind == "lang" and data.get("lang"):
                agent.session.lang = str(data["lang"])
    except WebSocketDisconnect:
        pass
    finally:
        for tk in pending:
            tk.cancel()
        await cancel_all(agent.session.id, agent.channel)


app.mount("/mcp", mcp.sse_app())  # MCP clients connect to /mcp/sse
app.mount("/static", StaticFiles(directory=DASHBOARD_DIR), name="static")


@app.get("/demo/bill")
async def demo_bill() -> FileResponse:
    """Demo electricity bill portal for Flow 1 (clearly marked demo; no real provider, no money)."""
    return FileResponse(Path(__file__).parent / "demo" / "bill.html")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(DASHBOARD_DIR / "index.html")
