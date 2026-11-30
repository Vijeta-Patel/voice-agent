"""Flow 3: a family member types (or dictates with Wispr Flow) an instruction on the dashboard.

Rules first (no key needed): open_app / find_app run the scripted skills. Everything else goes to the LLM planner.
No LLM key -> "LLM key not set" (open/find still work). Payments never happen from here: the planner stops and
says the phone's owner must give a spoken yes (requirements 6, Flow 3 step 6).
"""
import asyncio
import logging
import uuid

from server.agent.execute import execute
from server.agent.nlu.intent import nlu
from server.agent.nlu.lang import detect_language
from server.agent.nlu.rules import is_stop_command
from server.agent.planner import planner
from server.agent.prompts import t
from server.agent.skills.common import open_step
from server.agent.skills.find_app import find_app_steps
from server.core.control import control
from server.core.events import bus, log_step
from server.core.models import StateEvent, TranscriptEvent
from server.core.runtime import Cancelled, runtime
from server.core.safety import PaymentBlocked
from server.devices.adb_driver import KNOWN_APPS
from server.devices.base import DeviceDriver, DeviceError

log = logging.getLogger("command")


class CommandRunner:
    """One per device. One command at a time; Stop cancels it."""

    def __init__(self, device: DeviceDriver) -> None:
        self.dev = device
        self.sid = f"dash-{device.device_id}-{uuid.uuid4().hex[:6]}"
        self.lang = "hi"
        self.task: asyncio.Task | None = None
        control.bind(device.device_id, self.sid)

    @property
    def channel(self) -> str:
        return self.dev.device_id

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    async def say(self, text: str) -> None:
        await bus.publish(self.channel, TranscriptEvent(who="agent", text=text, lang=self.lang))

    async def state(self, state: str) -> None:
        await bus.publish(self.channel, StateEvent(state=state))

    async def submit(self, text: str) -> bool:
        """Start a command. False if another one is still running (only Stop interrupts)."""
        text = (text or "").strip()
        if not text:
            return False
        await bus.publish(self.channel, TranscriptEvent(who="user", text=text, lang=self.lang))
        if is_stop_command(text):
            await self.stop()
            return True
        if self.busy:
            await self.say(t("busy", self.lang))
            return False
        self.lang = detect_language(text, self.lang)
        runtime.reset(self.sid)
        self.task = runtime.attach_task(self.sid, asyncio.create_task(self._run(text)))
        return True

    async def stop(self) -> None:
        await control.stop_device(self.dev.device_id)
        await self.say(t("stopped", self.lang))
        await self.state("IDLE")

    async def _run(self, text: str) -> None:
        lang = self.lang
        await self.state("RUNNING")
        try:
            if planner.llm is not None:  # LLM key set: the planner reads the screen and decides every step
                result = await planner.run(text, self.dev, self.sid, lang=lang, speak=self.say, channel=self.channel)
                log.info("command %r -> %s in %d steps", text, result.status, result.steps)
                return
            # No key: rule-based fallback for opening / finding apps only.
            r = await nlu.parse(text, lang, None)
            if r.intent in ("open_app", "find_app") and r.slots.app and r.confidence >= 0.9:
                app = r.slots.app
                pkg = KNOWN_APPS.get(app.casefold())
                steps = find_app_steps(app, pkg, lang, self.channel) if r.intent == "find_app" \
                    else [open_step(app, pkg, lang)]
                res = await execute(steps, self.dev, self.sid, self.say, self.channel)
                if not res.ok:
                    await self.say(t("app_not_found", lang, app=app) if "not installed" in res.reason
                                   else t("escalate", lang))
                return
            if planner.llm is None:
                if r.intent in ("open_app", "find_app") and r.slots.app:  # guessed app name: still try it
                    res = await execute([open_step(r.slots.app, None, lang)], self.dev, self.sid, self.say,
                                        self.channel)
                    if res.ok:
                        return
                await self.say(t("llm_not_set", lang))
                await log_step(self.channel, "", "LLM key not set: planner unavailable", "skipped",
                               session_id=self.sid)
                return
            result = await planner.run(text, self.dev, self.sid, lang=lang, speak=self.say, channel=self.channel)
            log.info("command %r -> %s in %d steps", text, result.status, result.steps)
        except Cancelled:
            pass
        except (DeviceError, PaymentBlocked) as e:
            log.warning("command failed: %s", e)
            await self.say(t("escalate", lang))
            await log_step(self.channel, "", f"error: {e}", "fail", session_id=self.sid)
        finally:
            if not runtime.is_cancelled(self.sid):
                await self.state("IDLE")


class Commands:
    def __init__(self) -> None:
        self._runners: dict[str, CommandRunner] = {}

    def get(self, device: DeviceDriver) -> CommandRunner:
        r = self._runners.get(device.device_id)
        if r is None or r.dev is not device:
            r = self._runners[device.device_id] = CommandRunner(device)
        return r


commands = Commands()
