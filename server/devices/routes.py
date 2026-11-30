"""Device API: list phones, read the screen, screenshot, pairing (companion app, deferred)."""
import asyncio
import json
import logging

from fastapi import (
    APIRouter,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import Response

from server.devices.base import DeviceError
from server.devices.registry import registry

log = logging.getLogger("devices")

router = APIRouter()


@router.get("/api/devices")
async def api_devices() -> list[dict]:
    await registry.refresh_adb()
    return registry.list()


def _device(device_id: str):
    dev = registry.get(device_id)
    if dev is None:
        raise HTTPException(404, f"device {device_id!r} not connected")
    return dev


@router.get("/api/devices/{device_id}/screen")
async def api_screen(device_id: str) -> dict:
    try:
        return (await _device(device_id).get_screen()).model_dump()
    except DeviceError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/api/devices/{device_id}/screenshot")
async def api_screenshot(device_id: str) -> Response:
    try:
        return Response(await _device(device_id).screenshot(), media_type="image/png")
    except DeviceError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/api/pair")
async def api_pair() -> dict:
    """Dashboard shows this code; the companion app sends it in its `hello`."""
    return {"code": registry.new_pair_code()}


@router.websocket("/ws/device")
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
