"""Voice activity detection for phone audio: frames in, "speech_start" / "speech_end" events out.

Uses webrtcvad (prebuilt `webrtcvad-wheels`) when it imports, else an adaptive energy detector. Frames must be
10/20/30 ms of PCM16 mono at 8 or 16 kHz (Twilio sends 20 ms at 8 kHz = 320 bytes after mu-law decode).
"""
import array
import math
from collections import deque
from typing import Literal

try:  # optional native detector
    import webrtcvad  # type: ignore
except ImportError:  # pragma: no cover - depends on the image
    webrtcvad = None

Event = Literal["speech_start", "speech_end"]


def frame_rms(pcm: bytes) -> float:
    a = array.array("h", pcm[: len(pcm) // 2 * 2])
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0.0


class VAD:
    def __init__(self, rate: int = 8000, frame_ms: int = 20, aggressiveness: int = 2,
                 start_ms: int = 200, end_ms: int = 700, use_webrtc: bool = True) -> None:
        self.rate, self.frame_ms = rate, frame_ms
        self._vad = webrtcvad.Vad(aggressiveness) if (use_webrtc and webrtcvad is not None) else None
        n_start = max(1, start_ms // frame_ms)
        self._window: deque[bool] = deque(maxlen=n_start)
        self._need_on = max(1, int(n_start * 0.8))
        self._end_frames = max(1, end_ms // frame_ms)
        self._silent_run = 0
        self.in_speech = False
        self._noise = 300.0  # running noise floor (energy detector)

    @property
    def kind(self) -> str:
        return "webrtcvad" if self._vad is not None else "energy"

    def _is_speech(self, frame: bytes) -> bool:
        if self._vad is not None:
            try:
                return self._vad.is_speech(frame, self.rate)
            except Exception:  # noqa: BLE001 - wrong frame size: fall back for this frame
                pass
        level = frame_rms(frame)
        speech = level > max(3.0 * self._noise, 500.0)
        if not speech:  # adapt the floor only on non-speech frames
            self._noise = 0.95 * self._noise + 0.05 * level
        return speech

    def process(self, frame: bytes) -> Event | None:
        voiced = self._is_speech(frame)
        self._window.append(voiced)
        if not self.in_speech:
            if sum(self._window) >= self._need_on:
                self.in_speech, self._silent_run = True, 0
                return "speech_start"
            return None
        self._silent_run = 0 if voiced else self._silent_run + 1
        if self._silent_run >= self._end_frames:
            self.in_speech = False
            self._window.clear()
            return "speech_end"
        return None
