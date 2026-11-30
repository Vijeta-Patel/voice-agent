"""SilenceTimer: re-prompt after SILENCE_REPROMPT_SEC, hang up after SILENCE_HANGUP_SEC (+ callback SMS by caller).
Call reset() whenever the user speaks (VAD speech_start) or the agent finishes speaking."""
import asyncio
import inspect
from collections.abc import Awaitable, Callable

from server.core.config import get_settings

Callback = Callable[[], Awaitable[None] | None]


class SilenceTimer:
    def __init__(self, on_reprompt: Callback, on_hangup: Callback,
                 reprompt_sec: float | None = None, hangup_sec: float | None = None) -> None:
        s = get_settings()
        self.reprompt_sec = reprompt_sec if reprompt_sec is not None else s.silence_reprompt_sec
        self.hangup_sec = hangup_sec if hangup_sec is not None else s.silence_hangup_sec
        self.on_reprompt, self.on_hangup = on_reprompt, on_hangup
        self._task: asyncio.Task | None = None

    @staticmethod
    async def _call(cb: Callback) -> None:
        res = cb()
        if inspect.isawaitable(res):
            await res

    async def _run(self) -> None:
        await asyncio.sleep(self.reprompt_sec)
        await self._call(self.on_reprompt)
        await asyncio.sleep(max(0.0, self.hangup_sec - self.reprompt_sec))
        await self._call(self.on_hangup)

    def start(self) -> None:
        self.cancel()
        self._task = asyncio.create_task(self._run())

    def reset(self) -> None:
        self.start()

    def cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()
