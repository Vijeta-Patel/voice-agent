"""Twilio phone calls (C1b): a keypad phone calls our number and talks to the Dialog.

    POST /telephony/incoming  -> TwiML: <Start><Stream> (caller audio forked to us) + a long <Pause>
    WS   /telephony/stream    -> 20 ms mu-law frames -> VAD -> utterance -> Wispr -> Dialog
    Agent speech              -> live call update with <Say> (Twilio's free built-in TTS), then <Pause> again
    Barge-in                  -> caller speaks during <Say>: update the call to a bare <Pause> (cuts the speech)

<Start><Stream> keeps streaming across later TwiML updates, so we hear the caller while <Say> plays.
UNVERIFIED on a real call (no Twilio account here): voice names, Hindi <Say> quality, stream continuity across updates.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import time
import uuid
from collections import deque
from xml.sax.saxutils import quoteattr

import httpx
from fastapi import WebSocket, WebSocketDisconnect

from server.channels.phone_call import tts
from server.channels.phone_call.audio import mulaw_to_pcm16, resample
from server.channels.phone_call.dialog import Dialog, ScriptedBillService
from server.channels.phone_call.silence import SilenceTimer
from server.channels.phone_call.vad import VAD
from server.core.config import get_settings
from server.core.models import Session
from server.devices.redroid import pool
from server.speech.stt import FakeSTT, get_stt, pcm16_to_wav

log = logging.getLogger("twilio")

FRAME_BYTES = 320  # 20 ms of PCM16 at 8 kHz
PREROLL_FRAMES = 15  # keep 300 ms before speech_start so the first syllable isn't lost
MAX_UTTERANCE_SEC = 15
MIN_UTTERANCE_SEC = 0.3


# ---------- webhook ----------
def stream_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    return base + "/telephony/stream"


def incoming_twiml(base_url: str, caller: str = "", call_sid: str = "") -> str:
    params = "".join(f"<Parameter name={quoteattr(k)} value={quoteattr(v)}/>"
                     for k, v in (("caller", caller), ("call_sid", call_sid)) if v)
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>'
            f"<Start><Stream url={quoteattr(stream_url(base_url))} track=\"inbound_track\""
            f" statusCallback={quoteattr(base_url.rstrip('/') + '/telephony/stream-status')}"
            f' statusCallbackMethod="POST">{params}</Stream></Start>'
            '<Pause length="600"/></Response>')


def twilio_signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    """X-Twilio-Signature: base64(HMAC-SHA1(token, url + concat(sorted key+value)))."""
    payload = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()).decode()


def valid_signature(auth_token: str, url: str, params: dict[str, str], signature: str) -> bool:
    return hmac.compare_digest(twilio_signature(auth_token, url, params), signature or "")


# ---------- call control ----------
class TwilioREST:
    def __init__(self, sid: str, token: str) -> None:
        self.sid, self.token = sid, token

    async def update_call(self, call_sid: str, twiml: str) -> bool:
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.sid}/Calls/{call_sid}.json"
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.post(url, data={"Twiml": twiml}, auth=(self.sid, self.token))
        except httpx.HTTPError as e:
            log.warning("twilio update %s failed: %s", call_sid, e)
            return False
        if r.status_code >= 300:
            log.warning("twilio update %s -> %s %s", call_sid, r.status_code, r.text[:200])
            return False
        return True


def get_rest() -> TwilioREST | None:
    s = get_settings()
    return TwilioREST(s.twilio_account_sid, s.twilio_auth_token) if s.twilio_account_sid and s.twilio_auth_token else None


class TwilioSink:
    """SpeechSink + CallIO for one live call."""

    def __init__(self, call: "TwilioCall") -> None:
        self.call = call

    async def say(self, text: str, lang: str) -> None:
        await self.call.play(tts.twiml_say(text, lang), tts.speech_seconds(text))

    async def stop(self) -> None:
        await self.call.play(tts.twiml_pause(), 0, interrupt=True)


class CallIOAdapter:
    def __init__(self, sid: str, call: "TwilioCall") -> None:
        self.sid, self.call = sid, call

    async def say(self, text: str, lang: str) -> None:
        await tts.speak(self.sid, text, lang)

    async def hangup(self, text: str, lang: str) -> None:
        await tts.publish_transcript(self.sid, "agent", text, lang)
        await self.call.play(tts.twiml_hangup(text, lang), tts.speech_seconds(text))
        self.call.hung_up = True


# ---------- media stream ----------
class TwilioCall:
    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.rest = get_rest()
        self.stt = get_stt()
        self.vad = VAD(rate=8000, frame_ms=20)
        self.call_sid = ""
        self.caller = ""
        self.sid = f"call-{uuid.uuid4().hex[:8]}"
        self.dialog: Dialog | None = None
        self.speaking_until = 0.0
        self.hung_up = False
        self._lock = asyncio.Lock()   # one REST update at a time
        self._order = asyncio.Lock()  # lines play in order, each after the previous one finished
        self._barge = asyncio.Event()  # set by barge-in: stop waiting, speak now
        self._in_reprompt = False
        self._preroll: deque[bytes] = deque(maxlen=PREROLL_FRAMES)
        self._utterance = bytearray()
        self._pending: set[asyncio.Task] = set()
        self._silence_kick: asyncio.Task | None = None
        self.silence = SilenceTimer(self._reprompt, self._hangup_silent)

    # speech out
    async def _update(self, twiml: str, seconds: float) -> None:
        async with self._lock:
            if self.rest is None or not self.call_sid:
                log.info("call %s (no Twilio REST) would play: %s", self.sid, twiml[:160])
            else:
                await self.rest.update_call(self.call_sid, twiml)
            self.speaking_until = time.monotonic() + seconds

    async def play(self, twiml: str, seconds: float, interrupt: bool = False) -> None:
        """Each call update REPLACES what Twilio is saying, so a new line waits until the previous one has
        been spoken (else the bill amount / reference number gets cut off). Barge-in (`interrupt`) skips the wait."""
        if interrupt:
            self._barge.set()
            await self._update(twiml, seconds)
            return
        async with self._order:
            wait = self.speaking_until - time.monotonic()
            if wait > 0 and not self._barge.is_set():
                try:
                    await asyncio.wait_for(self._barge.wait(), wait)
                except asyncio.TimeoutError:
                    pass
            self._barge.clear()
            await self._update(twiml, seconds)
        self._arm_silence(seconds)

    def _arm_silence(self, after: float) -> None:
        """Silence timer starts once the agent has finished speaking and the dialog waits for an answer."""
        if self._in_reprompt:
            return  # the re-prompt is spoken BY the running timer: cancelling it here would loop forever
        if self._silence_kick and not self._silence_kick.done():
            self._silence_kick.cancel()

        async def kick() -> None:
            await asyncio.sleep(after)
            if self.dialog is not None and self.dialog.expecting_input:
                self.silence.start()

        self.silence.cancel()
        self._silence_kick = asyncio.create_task(kick())

    async def _reprompt(self) -> None:
        if self.dialog is not None:
            self._in_reprompt = True
            try:
                await self.dialog.on_silence_reprompt()
            finally:
                self._in_reprompt = False

    async def _hangup_silent(self) -> None:
        if self.dialog is not None:
            await self.dialog.on_silence_hangup()

    # call lifecycle
    async def on_start(self, start: dict) -> None:
        self.call_sid = start.get("callSid", "")
        params = start.get("customParameters") or {}
        self.caller = params.get("caller", "")
        session = Session(id=self.sid, channel="call", lang="en")
        bills = ScriptedBillService(self.sid, lambda text: tts.speak(self.sid, text, session.lang),
                                    pool.lease, pool.release)
        self.dialog = Dialog(session, CallIOAdapter(self.sid, self), bills, caller=self.caller)
        tts.register(self.sid, TwilioSink(self), channels=["calls"])
        log.info("call started %s from %s (sid %s)", self.call_sid, self.caller or "?", self.sid)
        if isinstance(self.stt, FakeSTT):
            await self.dialog.io.hangup(t_stt_not_set(), "hi")
            return
        await self.dialog.start()

    async def on_media(self, payload_b64: str) -> None:
        pcm = mulaw_to_pcm16(base64.b64decode(payload_b64))
        for i in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
            await self._frame(pcm[i:i + FRAME_BYTES])

    async def _frame(self, frame: bytes) -> None:
        ev = self.vad.process(frame)
        if ev == "speech_start":
            self.silence.cancel()
            if time.monotonic() < self.speaking_until:
                await self.barge_in()
            self._utterance = bytearray(b"".join(self._preroll))
        if self.vad.in_speech or ev == "speech_end":
            self._utterance.extend(frame)
            if len(self._utterance) > MAX_UTTERANCE_SEC * 8000 * 2:
                ev = "speech_end"
        else:
            self._preroll.append(frame)
        if ev == "speech_end":
            pcm, self._utterance = bytes(self._utterance), bytearray()
            if len(pcm) >= MIN_UTTERANCE_SEC * 8000 * 2:
                tk = asyncio.create_task(self._transcribe(pcm))
                self._pending.add(tk)
                tk.add_done_callback(self._pending.discard)
            else:
                self._arm_silence(0)  # a cough/click cancelled the silence timer: start it again

    async def barge_in(self) -> None:
        if self.hung_up:
            return  # "ok thank you" over the goodbye must not cancel the hang-up
        self.speaking_until = 0.0
        await tts.barge_in(self.sid)

    async def _transcribe(self, pcm8k: bytes) -> None:
        if self.dialog is None:
            return
        try:
            res = await self.stt.transcribe(pcm16_to_wav(resample(pcm8k, 8000, 16000)), self.dialog.lang)
        except Exception as e:  # noqa: BLE001 - STTError or anything else: re-ask, never go silent
            log.warning("wispr on call %s: %s", self.sid, e)
            await self.dialog.on_low_confidence()
            return
        if res.text:
            await tts.publish_transcript(self.sid, "user", res.text, self.dialog.lang)
        await self.dialog.on_utterance(res.text, res.confidence)

    async def close(self) -> None:
        self.silence.cancel()
        if self._silence_kick:
            self._silence_kick.cancel()
        for tk in self._pending:
            tk.cancel()
        if self.dialog is not None:
            await self.dialog.close()
        tts.unregister(self.sid)

    async def run(self) -> None:
        try:
            while True:
                msg = json.loads(await self.ws.receive_text())
                event = msg.get("event")
                if event == "start":
                    await self.on_start(msg.get("start") or {})
                elif event == "media":
                    media = msg.get("media") or {}
                    if media.get("track", "inbound") == "inbound":
                        await self.on_media(media.get("payload", ""))
                elif event == "stop":
                    break
        except WebSocketDisconnect:
            pass
        finally:
            await self.close()
            log.info("call ended %s", self.sid)


def t_stt_not_set() -> str:
    from server.agent.prompts import t
    return t("stt_not_set", "hi")
