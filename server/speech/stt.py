"""Wispr Flow speech-to-text (the only STT, sponsor rule). Docs: api-docs.wisprflow.ai.

Two ways in:
  - WisprSTT.transcribe(wav_bytes, lang_hint) -> STTResult      REST, one clip (voice page: record, then send)
  - WisprSTT.stream(audio_iter, lang_hint) -> async iter[STTResult]  WebSocket (phone calls)
Audio: mono 16-bit PCM, 16 kHz. stream() takes raw PCM16 chunks of any size and re-packs them into
fixed 1 s packets (docs: constant packet duration; varying it "can cause unexpected failures").

UNVERIFIED against the live API (no key yet), flagged in docs/planning/requirements.md section 16:
  - whether each WebSocket packet is a full WAV (RIFF header) or raw PCM -> PACKET_AS_WAV
  - meaning of `volumes` (we send RMS 0..1 per packet)
Wispr returns no confidence score; STTResult.confidence is None and Dialog uses the fallback rule.
"""
import array
import asyncio
import base64
import io
import json
import logging
import math
import urllib.parse
import wave
from dataclasses import dataclass
from typing import AsyncIterator

import httpx
import websockets

from server.core.config import get_settings

log = logging.getLogger("wispr")

BASE = "https://platform-api.wisprflow.ai/api/v1/dash"
WS_URL = "wss://platform-api.wisprflow.ai/api/v1/dash/ws"
SAMPLE_RATE = 16000
PACKET_SEC = 1.0
PACKET_BYTES = int(SAMPLE_RATE * PACKET_SEC) * 2
PACKET_AS_WAV = True


class STTError(RuntimeError):
    pass


class STTNotConfigured(STTError):
    pass


@dataclass
class STTResult:
    text: str
    final: bool
    lang: str | None = None
    confidence: float | None = None  # Wispr gives none


def pcm16_to_wav(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def rms(pcm: bytes) -> float:
    a = array.array("h", pcm[: len(pcm) // 2 * 2])
    if not a:
        return 0.0
    return min(1.0, math.sqrt(sum(x * x for x in a) / len(a)) / 32768)


def _lang_list(lang_hint: str | None) -> list[str]:
    # One code forces that language; Hinglish speakers switch, so give hi+en for Hindi.
    if not lang_hint:
        return []
    return ["hi", "en"] if lang_hint == "hi" else [lang_hint]


class WisprSTT:
    def __init__(self, api_key: str | None = None, ws_url: str = WS_URL, base_url: str = BASE) -> None:
        self.api_key = api_key if api_key is not None else get_settings().wispr_api_key
        self.ws_url, self.base_url = ws_url, base_url

    def _require_key(self) -> None:
        if not self.api_key:
            raise STTNotConfigured("WISPR_API_KEY not set")

    async def transcribe(self, wav: bytes, lang_hint: str | None = None, timeout: float = 30) -> STTResult:
        self._require_key()
        body: dict = {"audio": base64.b64encode(wav).decode()}
        if langs := _lang_list(lang_hint):
            body["language"] = langs
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(f"{self.base_url}/api", json=body, headers={"Authorization": f"Bearer {self.api_key}"})
        except httpx.HTTPError as e:
            raise STTError(f"Wispr unreachable: {e!r}") from e
        if r.status_code != 200:
            raise STTError(f"Wispr REST {r.status_code}: {r.text[:200]}")
        try:
            data = r.json()
        except ValueError as e:
            raise STTError(f"Wispr returned invalid JSON: {r.text[:120]}") from e
        return STTResult(text=(data.get("text") or "").strip(), final=True, lang=data.get("detected_language"))

    async def stream(self, audio_iter: AsyncIterator[bytes], lang_hint: str | None = None) -> AsyncIterator[STTResult]:
        """PCM16 16 kHz chunks in -> partial/final transcripts out. Ends after the final transcript."""
        self._require_key()
        url = f"{self.ws_url}?api_key={urllib.parse.quote('Bearer ' + self.api_key)}"
        async with websockets.connect(url, max_size=2**22) as ws:
            await ws.send(json.dumps({"type": "auth", "access_token": self.api_key, "language": _lang_list(lang_hint)}))
            first = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if first.get("status") != "auth":
                raise STTError(f"Wispr auth failed: {first}")

            async def sender() -> None:
                pos, buf = 0, b""

                async def send(packet: bytes) -> None:
                    nonlocal pos
                    data = pcm16_to_wav(packet) if PACKET_AS_WAV else packet
                    await ws.send(json.dumps({
                        "type": "append",
                        "position": pos,
                        "audio_packets": {
                            "packets": [base64.b64encode(data).decode()],
                            "volumes": [rms(packet)],
                            "packet_duration": PACKET_SEC,
                            "audio_encoding": "wav",
                            "byte_encoding": "base64",
                        },
                    }))
                    pos += 1

                async for chunk in audio_iter:
                    buf += chunk
                    while len(buf) >= PACKET_BYTES:
                        await send(buf[:PACKET_BYTES])
                        buf = buf[PACKET_BYTES:]
                if buf:  # pad the tail to a full packet: packet duration must stay constant
                    await send(buf + b"\0" * (PACKET_BYTES - len(buf)))
                await ws.send(json.dumps({"type": "commit", "total_packets": pos}))

            send_task = asyncio.create_task(sender())
            try:
                async for raw in ws:
                    msg = json.loads(raw)
                    status = msg.get("status")
                    if status == "text":
                        body = msg.get("body") or {}
                        res = STTResult(text=(body.get("text") or "").strip(), final=bool(msg.get("final")),
                                        lang=body.get("detected_language"))
                        yield res
                        if res.final:
                            break
                    elif status == "error":
                        raise STTError(f"Wispr error: {msg}")
                    else:
                        log.debug("wispr info: %s", msg)
                if send_task.done() and send_task.exception():
                    raise STTError(f"sending audio failed: {send_task.exception()}")
            finally:
                send_task.cancel()


class FakeSTT:
    """No key / tests: 'audio' is UTF-8 text. Lets the whole pipeline run with typed input."""

    async def transcribe(self, wav: bytes, lang_hint: str | None = None) -> STTResult:
        return STTResult(text=wav.decode("utf-8", "ignore").strip(), final=True, lang=lang_hint)

    async def stream(self, audio_iter: AsyncIterator[bytes], lang_hint: str | None = None) -> AsyncIterator[STTResult]:
        text = ""
        async for chunk in audio_iter:
            text += chunk.decode("utf-8", "ignore")
            yield STTResult(text=text.strip(), final=False, lang=lang_hint)
        yield STTResult(text=text.strip(), final=True, lang=lang_hint)


class ElevenLabsSTT:
    """Fallback speech-to-text (ElevenLabs Scribe) used only when no Wispr key is set. One clip in, text out."""

    URL = "https://api.elevenlabs.io/v1/speech-to-text"

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key if api_key is not None else get_settings().elevenlabs_api_key

    async def transcribe(self, wav: bytes, lang_hint: str | None = None, timeout: float = 30) -> STTResult:
        if not self.api_key:
            raise STTNotConfigured("ELEVENLABS_API_KEY not set")
        data = {"model_id": "scribe_v1"}
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(self.URL, headers={"xi-api-key": self.api_key}, data=data,
                                 files={"file": ("audio.wav", wav, "audio/wav")})
        except httpx.HTTPError as e:
            raise STTError(f"ElevenLabs unreachable: {e!r}") from e
        if r.status_code != 200:
            raise STTError(f"ElevenLabs {r.status_code}: {r.text[:200]}")
        try:
            body = r.json()
        except ValueError as e:
            raise STTError("ElevenLabs returned invalid JSON") from e
        lang = (body.get("language_code") or "")[:2] or None
        return STTResult(text=(body.get("text") or "").strip(), final=True, lang=lang)


def get_stt() -> "WisprSTT | ElevenLabsSTT | FakeSTT":
    """Wispr Flow first (the sponsor STT); ElevenLabs only while no Wispr key is set; else typed input."""
    s = get_settings()
    if s.wispr_enabled:
        return WisprSTT()
    if s.elevenlabs_api_key:
        return ElevenLabsSTT()
    return FakeSTT()
