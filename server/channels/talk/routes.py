"""Phone chat page channel (/talk): typed text or mic audio in, the agent works on the same phone, spoken replies out."""
import asyncio
import json
import logging
from pathlib import Path

from fastapi import (
    APIRouter,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse

from server.agent.prompts import t
from server.channels.talk.agent import TalkAgent
from server.core.control import control
from server.core.safety import cancel_all
from server.devices.registry import registry
from server.speech.stt import FakeSTT, STTError, get_stt, pcm16_to_wav

log = logging.getLogger("talk")

router = APIRouter()


@router.get("/talk")
async def talk_page() -> FileResponse:
    """Voice page (Flow 2): device picker, mic, captions, browser TTS, Stop."""
    return FileResponse(Path(__file__).parent / "channels" / "talk" / "talk.html")


@router.websocket("/ws/talk/{device_id}")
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
