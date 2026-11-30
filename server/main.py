"""FastAPI app. Starts with zero env vars and zero devices (requirements.md R4/R5)."""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .brain.command import commands
from .brain.control import control
from .brain.planner import element_at
from .brain.runtime import runtime
from .brain.prompts import t
from .brain.safety import cancel_all, is_payment_action
from .config import get_settings
from .devices.base import DeviceError
from .devices.registry import registry
from .devices.stream import streams
from .events import bus, log_step
from .mcp_server.server import mcp
from .voice.callsim import run_callsim
from .voice.talk import TalkAgent
from .voice.twilio_gateway import TwilioCall, incoming_twiml, valid_signature
from .voice.vad import webrtcvad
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


# The app has no login. Anything arriving through a public tunnel (Twilio's webhook) may only reach
# /telephony/*; the dashboard, voice page, MCP and controls answer only on this machine (or `adb reverse`).
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
_LAN_PREFIXES = ("192.168.", "10.", "172.")


def _is_local(host: str) -> bool:
    name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    return name in _LOCAL_HOSTS or name.startswith(_LAN_PREFIXES) or name in ("app", "host.docker.internal", "testserver")


class TunnelGuard:
    """ASGI middleware: covers WebSockets too (the dashboard socket can approve payments and send commands)."""

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            host = dict(scope.get("headers") or []).get(b"host", b"").decode()
            path = scope.get("path", "")
            if not _is_local(host) and not path.startswith(("/telephony/", "/health")):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await Response("Not available from outside this machine.", status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(TunnelGuard)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/config")
async def api_config() -> dict:
    s = get_settings()
    return {
        "wispr": s.wispr_enabled,
        "stt": s.stt_provider,
        "llm": s.llm_enabled,
        "twilio": s.twilio_enabled,
        "redis": getattr(app.state, "sessions", None) is not None and app.state.sessions.kind == "redis",
        "redroid": len(s.redroid_list),
        "devices": len(registry.list()),
        "payment_approval_limit": s.payment_approval_limit,
        "llm_provider": s.provider if s.llm_enabled else "",
        "vad": "webrtcvad" if webrtcvad is not None else "energy",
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
    Deferred: no companion app in Round 2 (ADB only); kept for the finale."""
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


async def dashboard_message(channel: str, data: dict) -> dict | None:
    """Dashboard -> server (contract 7.4). Returns an optional reply for this dashboard only."""
    kind = data.get("type")
    dev = registry.get(channel)
    if kind in ("approve", "reject"):
        n = control.resolve_approvals(channel, kind == "approve", str(data.get("session_id") or ""))
        if not n and data.get("session_id"):
            n = int(runtime.resolve_approval(str(data["session_id"]), kind == "approve"))
        return {"type": "notice", "text": "approved" if kind == "approve" else "rejected"} if n else \
            {"type": "notice", "text": "nothing is waiting for approval"}
    if dev is None:
        return {"type": "notice", "text": f"device {channel} is not connected"}
    if kind == "command":
        ok = await commands.get(dev).submit(str(data.get("text", "")))
        return None if ok else {"type": "notice", "text": "busy: press Stop first"}
    if kind == "stop":
        await commands.get(dev).stop()  # stops every session on this device (dashboard, voice page, call)
        return None
    if kind == "takeover":
        on = bool(data.get("on"))
        control.set_takeover(channel, on)
        await bus.publish(channel, {"type": "takeover", "on": on})
        return None
    if kind in ("tap", "type"):
        if not control.is_takeover(channel):
            return {"type": "notice", "text": "turn on Take over first"}
        try:
            if kind == "tap":
                x, y = int(data["x"]), int(data["y"])
                screen = await dev.get_screen()
                el = element_at(screen, x, y)
                if is_payment_action(screen, el):  # el None = unknown spot: refused if payment words are on screen
                    return {"type": "notice", "text": "payments need the parent's spoken yes; not tapped"}
                await dev.tap((x, y))
                label = f"manual tap ({x},{y})" + (f" {el.text or el.desc}" if el is not None and (el.text or el.desc) else "")
            else:
                text = str(data.get("text", ""))
                await dev.type(text)
                label = f"manual type {text!r}"
        except (DeviceError, KeyError, ValueError) as e:
            return {"type": "notice", "text": f"failed: {e}"}
        png = None
        try:
            await asyncio.sleep(0.5)
            png = await dev.screenshot()
        except DeviceError:
            pass
        await log_step(channel, "", label, "ok", png, session_id="takeover")
        return None
    return {"type": "notice", "text": f"unknown message {kind!r}"}


@app.websocket("/ws/dashboard/{channel}")
async def ws_dashboard(ws: WebSocket, channel: str) -> None:
    """Streams EventBus events for a device (or "sms" / "calls") and takes dashboard commands (contract 7.4)."""
    await ws.accept()
    lock = asyncio.Lock()

    async def send(ev: dict) -> None:
        async with lock:
            await ws.send_json(ev)

    for ev in bus.history(channel):
        await send(ev)
    if registry.get(channel) is not None:
        await send({"type": "takeover", "on": control.is_takeover(channel)})
    q = bus.subscribe(channel)
    streams.ensure(channel)  # channel == device_id -> live screen at ~1 fps

    async def pump() -> None:
        while True:
            await send(await q.get())

    pump_task = asyncio.create_task(pump())
    busy: set[asyncio.Task] = set()

    async def handle(data: dict) -> None:
        reply = await dashboard_message(channel, data)
        if reply:
            await send(reply)

    try:
        while True:
            try:
                data = json.loads(await ws.receive_text())
            except json.JSONDecodeError:
                continue
            data = data if isinstance(data, dict) else {}
            if data.get("type") == "stop":
                await handle(data)  # never queued behind a slow take-over tap or command
                continue
            tk = asyncio.create_task(handle(data))
            busy.add(tk)
            tk.add_done_callback(busy.discard)
    except WebSocketDisconnect:
        pass
    finally:
        pump_task.cancel()
        for tk in busy:
            tk.cancel()
        bus.unsubscribe(channel, q)


@app.post("/api/devices/{device_id}/command")
async def api_command(device_id: str, body: dict) -> dict:
    """Same as the dashboard command box: {"text": "open YouTube and search bhajan"}."""
    ok = await commands.get(_device(device_id)).submit(str(body.get("text", "")))
    return {"ok": ok, "session_id": commands.get(_device(device_id)).sid}


@app.post("/api/devices/{device_id}/stop")
async def api_device_stop(device_id: str) -> dict:
    await commands.get(_device(device_id)).stop()
    return {"ok": True}


# ---- Flow 1: phone calls ----
@app.post("/telephony/incoming")
async def telephony_incoming(request: Request) -> Response:
    """Twilio voice webhook. Verifies X-Twilio-Signature when TWILIO_AUTH_TOKEN and PUBLIC_BASE_URL are set."""
    s = get_settings()
    # Signature covers EVERY posted field, including empty ones: parse the raw body, keep blanks.
    from urllib.parse import parse_qsl
    raw = (await request.body()).decode()
    form = dict(parse_qsl(raw, keep_blank_values=True))
    base = s.public_base_url.rstrip("/")
    if s.twilio_auth_token and base:
        sig = request.headers.get("x-twilio-signature", "")
        if s.twilio_verify_signature and not valid_signature(s.twilio_auth_token, base + "/telephony/incoming", form, sig):
            # Diagnose: which URL did Twilio actually sign? (typo/space/slash in the console URL)
            seen = str(request.url).replace("http://", "https://", 1)
            variants = {"as received": seen, "trailing slash": base + "/telephony/incoming/",
                        "leading space": " " + base + "/telephony/incoming"}
            hit = [k for k, u in variants.items() if valid_signature(s.twilio_auth_token, u, form, sig)]
            log.warning("bad Twilio signature: expected URL %s; matches %s; received %s; %d fields: %s",
                        base + "/telephony/incoming", hit or "none", seen, len(form), sorted(form))
            log.warning("AccountSid in request %s the one in .env (request ...%s, .env ...%s)",
                        "MATCHES" if form.get("AccountSid") == s.twilio_account_sid else "DIFFERS FROM",
                        form.get("AccountSid", "")[-6:], s.twilio_account_sid[-6:])
            raise HTTPException(403, "bad Twilio signature")
    if not base:
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        base = f"{'https' if proto == 'https' else 'http'}://{request.headers.get('host', request.url.netloc)}"
    xml = incoming_twiml(base, caller=form.get("From", ""), call_sid=form.get("CallSid", ""))
    return Response(xml, media_type="application/xml")


@app.post("/telephony/stream-status")
async def telephony_stream_status(request: Request) -> Response:
    """Twilio reports stream-started / stream-stopped / stream-error here (with an error code)."""
    from urllib.parse import parse_qsl
    form = dict(parse_qsl((await request.body()).decode(), keep_blank_values=True))
    log.warning("twilio stream status: %s", {k: v for k, v in form.items() if k.startswith("Stream") or k == "CallSid"})
    return Response(status_code=204)


@app.websocket("/telephony/stream")
async def telephony_stream(ws: WebSocket) -> None:
    await ws.accept()
    await TwilioCall(ws).run()


@app.websocket("/ws/callsim")
async def ws_callsim(ws: WebSocket) -> None:
    """Dashboard call simulator: the Flow 1 dialog with typed text + browser TTS. ?device=<id>&lang=hi"""
    await run_callsim(ws, ws.query_params.get("device") or None)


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

    agent = TalkAgent(dev, send, lang=ws.query_params.get("lang", "en"))
    control.bind(device_id, agent.session.id)  # dashboard Stop / Approve reach this voice page too
    stt = get_stt()
    audio = bytearray()
    pending: set[asyncio.Task] = set()

    async def transcribe(pcm: bytes) -> None:
        try:
            if isinstance(stt, FakeSTT):
                await send({"type": "error", "text": "Speech-to-text key not set: type instead"})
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
        control.unbind(device_id, agent.session.id)


app.mount("/mcp", mcp.sse_app())  # MCP clients connect to /mcp/sse
app.mount("/static", StaticFiles(directory=DASHBOARD_DIR), name="static")


@app.get("/demo/bill")
async def demo_bill() -> FileResponse:
    """Demo electricity bill portal for Flow 1 (clearly marked demo; no real provider, no money)."""
    return FileResponse(Path(__file__).parent / "demo" / "bill.html")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(DASHBOARD_DIR / "index.html")
