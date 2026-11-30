"""speak(sid, text, lang): one call for every TTS path (Wispr has no TTS; free built-ins only).

Each live conversation registers a SpeechSink for its session id:
  - phone call      -> TwilioSink: <Say> via a live call update (Twilio's built-in TTS)
  - call simulator  -> JSON {"type":"say"} to the dashboard, which uses browser speechSynthesis
  - voice page      -> the same JSON to /talk (TalkAgent sends it itself)
barge_in(sid) cuts the current speech. Every spoken line is also published as a transcript event.
"""
import logging
from typing import Protocol
from xml.sax.saxutils import escape

from server.core.events import bus
from server.core.models import TranscriptEvent

log = logging.getLogger("tts")

LANG_TAGS = {"hi": "hi-IN", "en": "en-IN", "mr": "mr-IN", "ta": "ta-IN", "te": "te-IN", "kn": "kn-IN", "bn": "bn-IN"}


class SpeechSink(Protocol):
    async def say(self, text: str, lang: str) -> None: ...
    async def stop(self) -> None: ...


_sinks: dict[str, SpeechSink] = {}
_channels: dict[str, list[str]] = {}


def register(sid: str, sink: SpeechSink, channels: list[str] | None = None) -> None:
    _sinks[sid] = sink
    _channels[sid] = channels or []


def add_channel(sid: str, channel: str) -> None:
    chans = _channels.setdefault(sid, [])
    if channel not in chans:
        chans.append(channel)


def unregister(sid: str) -> None:
    _sinks.pop(sid, None)
    _channels.pop(sid, None)


async def publish_transcript(sid: str, who: str, text: str, lang: str) -> None:
    for ch in _channels.get(sid, []):
        await bus.publish(ch, TranscriptEvent(who=who, text=text, lang=lang))  # type: ignore[arg-type]


async def speak(sid: str, text: str, lang: str = "hi") -> None:
    if not text:
        return
    await publish_transcript(sid, "agent", text, lang)
    sink = _sinks.get(sid)
    if sink is None:
        log.info("speak (no sink) %s: %s", sid, text)
        return
    await sink.say(text, lang)


async def barge_in(sid: str) -> None:
    sink = _sinks.get(sid)
    if sink is not None:
        await sink.stop()


def speech_seconds(text: str) -> float:
    """Rough speaking time for Twilio <Say>: ~2.6 words/s plus a little latency."""
    return 0.8 + len(text.split()) / 2.6


# ---- TwiML ----
def twilio_voice(lang: str) -> tuple[str, str]:
    """(voice, language) for <Say>. Polly.Aditi speaks Hindi and Indian English; Google voices for the rest."""
    tag = LANG_TAGS.get(lang, "hi-IN")
    if lang in ("hi", "en"):
        return "Polly.Aditi", tag
    return f"Google.{tag}-Standard-A", tag


def twiml_say(text: str, lang: str, then_pause: int = 600) -> str:
    voice, tag = twilio_voice(lang)
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response><Say voice="{voice}" language="{tag}">'
            f"{escape(text)}</Say><Pause length=\"{then_pause}\"/></Response>")


def twiml_pause(seconds: int = 600) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response><Pause length="{seconds}"/></Response>'


def twiml_hangup(text: str, lang: str) -> str:
    voice, tag = twilio_voice(lang)
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response><Say voice="{voice}" language="{tag}">'
            f"{escape(text)}</Say><Hangup/></Response>")
