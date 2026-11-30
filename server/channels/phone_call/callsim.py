"""Call simulator: the Flow 1 Dialog driven by typed (or Wispr-dictated) text from the dashboard, spoken with
browser speechSynthesis. Same Dialog, same safety gate, same bill skill as a real Twilio call; lets the demo and
the judges try Flow 1 with no Twilio account. Device: the dashboard's selected phone, else a leased Redroid."""
import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import WebSocket, WebSocketDisconnect

from server.channels.phone_call import tts
from server.channels.phone_call.dialog import Dialog, ScriptedBillService
from server.channels.phone_call.silence import SilenceTimer
from server.core.models import Session
from server.devices.base import DeviceDriver
from server.devices.redroid import pool
from server.devices.registry import registry

log = logging.getLogger("callsim")
Send = Callable[[dict], Awaitable[None]]


class BrowserSink:
    def __init__(self, send: Send) -> None:
        self.send = send

    async def say(self, text: str, lang: str) -> None:
        await self.send({"type": "say", "text": text, "lang": lang})

    async def stop(self) -> None:
        await self.send({"type": "stop_speaking"})


class SimIO:
    def __init__(self, sid: str, send: Send) -> None:
        self.sid, self.send = sid, send

    async def say(self, text: str, lang: str) -> None:
        await tts.speak(self.sid, text, lang)

    async def hangup(self, text: str, lang: str) -> None:
        await tts.speak(self.sid, text, lang)
        await self.send({"type": "hangup"})


def device_lease(device_id: str | None) -> tuple[Callable[[str], Awaitable[DeviceDriver]], Callable[[str], Awaitable[None]]]:
    if device_id and registry.get(device_id) is not None:
        async def lease(_sid: str) -> DeviceDriver:
            dev = registry.get(device_id)
            if dev is None:
                raise RuntimeError(f"device {device_id} disconnected")
            return dev

        async def release(_sid: str) -> None:
            dev = registry.get(device_id)
            if dev is not None:
                await dev.home()
        return lease, release
    return pool.lease, pool.release


async def run_callsim(ws: WebSocket, device_id: str | None, caller: str = "+910000000000") -> None:
    await ws.accept()
    lock = asyncio.Lock()

    async def send(msg: dict) -> None:
        async with lock:
            try:
                await ws.send_json(msg)
            except RuntimeError:
                pass

    sid = f"sim-{uuid.uuid4().hex[:8]}"
    session = Session(id=sid, channel="call", lang=ws.query_params.get("lang", "en"))
    lease, release = device_lease(device_id)
    bills = ScriptedBillService(sid, lambda text: tts.speak(sid, text, session.lang), lease, release)
    dialog = Dialog(session, SimIO(sid, send), bills, caller=caller)
    tts.register(sid, BrowserSink(send), channels=["calls"])
    silence = SilenceTimer(dialog.on_silence_reprompt, dialog.on_silence_hangup)
    watcher: asyncio.Task | None = None

    async def arm_when_idle() -> None:
        """Silence timer runs only while the dialog is waiting for an answer."""
        if dialog.task is not None:
            await asyncio.wait({dialog.task})
        if dialog.expecting_input:
            silence.start()

    def arm() -> None:
        nonlocal watcher
        if watcher is not None and not watcher.done():
            watcher.cancel()
        watcher = asyncio.create_task(arm_when_idle())

    await send({"type": "session", "session_id": sid})
    await dialog.start()
    arm()
    try:
        while not dialog.ended:
            data = await ws.receive_json()
            kind = data.get("type")
            if kind == "text":
                silence.cancel()
                text = str(data.get("text", ""))
                await tts.publish_transcript(sid, "user", text, session.lang)
                await dialog.on_utterance(text)
                arm()
            elif kind == "stop":
                silence.cancel()
                await dialog.stop()
                arm()
            elif kind == "hangup":
                break
    except WebSocketDisconnect:
        pass
    finally:
        silence.cancel()
        if watcher is not None:
            watcher.cancel()
        await dialog.close()
        tts.unregister(sid)
