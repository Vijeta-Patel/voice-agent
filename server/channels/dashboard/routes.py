"""Family dashboard channel: live screen + step log over WebSocket, typed commands, Stop, take over, family approval."""
import asyncio
import json
import logging

from fastapi import (
    APIRouter,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)

from server.agent.planner import element_at
from server.channels.dashboard.command import commands
from server.core.control import control
from server.core.events import bus, log_step
from server.core.runtime import runtime
from server.core.safety import cancel_all, is_payment_action
from server.devices.base import DeviceError
from server.devices.registry import registry
from server.devices.routes import _device
from server.devices.stream import streams

log = logging.getLogger("dashboard")

router = APIRouter()


@router.post("/api/sessions/{session_id}/stop")
async def api_stop(session_id: str) -> dict:
    """Dashboard / voice page Stop button."""
    await cancel_all(session_id)
    return {"ok": True}


@router.post("/api/sessions/{session_id}/approval")
async def api_approval(session_id: str, body: dict) -> dict:
    """Dashboard Approve/Reject for a payment above PAYMENT_APPROVAL_LIMIT. Body: {"approved": true|false}."""
    if not runtime.resolve_approval(session_id, bool(body.get("approved"))):
        raise HTTPException(404, "no approval pending for this session")
    return {"ok": True}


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


@router.websocket("/ws/dashboard/{channel}")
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


@router.post("/api/devices/{device_id}/command")
async def api_command(device_id: str, body: dict) -> dict:
    """Same as the dashboard command box: {"text": "open YouTube and search bhajan"}."""
    ok = await commands.get(_device(device_id)).submit(str(body.get("text", "")))
    return {"ok": ok, "session_id": commands.get(_device(device_id)).sid}


@router.post("/api/devices/{device_id}/stop")
async def api_device_stop(device_id: str) -> dict:
    await commands.get(_device(device_id)).stop()
    return {"ok": True}
