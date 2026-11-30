"""Voice page agent (Flow 2, C8). One TalkAgent per open /talk page (= one session on one device).

Text in (Wispr transcript or typed) -> NLU -> skills -> spoken reply out (browser speechSynthesis).
Teammate's Dialog can replace `on_text` later; the safety rules here are the same gate calls.
"""
import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from server.agent.cart import Cart
from server.agent.execute import execute
from server.agent.nlu.intent import extract_items, nlu
from server.agent.nlu.lang import detect_language
from server.agent.nlu.rules import classify_yes_no, is_stop_command
from server.agent.planner import planner
from server.agent.prompts import t
from server.agent.skills import blinkit
from server.agent.skills.common import open_step
from server.agent.skills.find_app import find_app_steps
from server.core.events import bus
from server.core.models import Session, StateEvent, TranscriptEvent
from server.core.runtime import Cancelled, runtime
from server.core.safety import (
    cancel_all,
    guard_single_payment,
    needs_family_approval,
    require_spoken_consent,
    wait_family_approval,
)
from server.devices.adb_driver import KNOWN_APPS
from server.devices.base import DeviceDriver
from server.devices.ui_tree import find_element

log = logging.getLogger("talk")
Send = Callable[[dict], Awaitable[None]]


class TalkAgent:
    def __init__(self, device: DeviceDriver, send: Send, lang: str = "hi") -> None:
        self.dev = device
        self.send = send
        self.session = Session(id=f"talk-{uuid.uuid4().hex[:8]}", lang=lang, channel="app", device_id=device.device_id)
        self.cart: Cart | None = None
        self.task: asyncio.Task | None = None

    @property
    def channel(self) -> str:
        return self.dev.device_id  # dashboard watches the device channel

    async def say(self, text: str) -> None:
        await self.send({"type": "say", "text": text, "lang": self.session.lang})
        await bus.publish(self.channel, TranscriptEvent(who="agent", text=text, lang=self.session.lang))

    async def set_state(self, state: str) -> None:
        self.session.state = state
        await self.send({"type": "state", "state": state})
        await bus.publish(self.channel, StateEvent(state=state))

    async def send_cart(self) -> None:
        if self.cart:
            await self.send({"type": "cart", "items": [i.model_dump() for i in self.cart.items()],
                             "total": self.cart.total})

    # ---- entry points ----
    async def stop(self) -> None:
        await cancel_all(self.session.id, self.channel)
        runtime.reset(self.session.id)
        await self.set_state("IDLE")
        await self.say(t("stopped", self.session.lang))

    async def on_text(self, text: str, confidence: float | None = None) -> None:
        text = (text or "").strip()
        await self.send({"type": "transcript", "who": "user", "text": text})
        await bus.publish(self.channel, TranscriptEvent(who="user", text=text, lang=self.session.lang))
        if is_stop_command(text):
            await self.stop()
            return
        if self.task and not self.task.done():
            return  # busy; only Stop interrupts a running task
        if self.session.state == "IDLE" or self.session.state == "GREET":
            self.session.lang = detect_language(text, self.session.lang)
        self.task = runtime.attach_task(self.session.id, asyncio.create_task(self._handle(text)))

    async def _handle(self, text: str) -> None:
        try:
            if self.session.state == "ASK_ITEMS":
                await self._on_items(text)
            elif self.session.state == "CONFIRM_PAYMENT":
                await self._on_consent(text)
            elif self.session.state == "CART_REVIEW":
                await self._on_cart_reply(text)
            else:
                await self._on_command(text)
        except Cancelled:
            pass
        except Exception as e:  # noqa: BLE001 - never leave the user in silence on "RUNNING"
            log.warning("talk task failed: %r", e)
            await self.say(t("escalate", self.session.lang))
            await self.set_state("IDLE")

    # ---- states ----
    def _low_confidence(self, text: str, conf: float) -> bool:
        return conf < 0.5 or len(text) < 2

    async def _on_command(self, text: str) -> None:
        lang = self.session.lang
        if planner.llm is not None:  # LLM key set: no fixed scripts, the planner does the whole task
            await self.set_state("RUNNING")
            # No `consent` passed: the planner stops at any payment and asks the person to finish it.
            await planner.run(text, self.dev, self.session.id, lang=lang, speak=self.say, channel=self.channel,
                              session=self.session)
            await self.set_state("IDLE")
            return
        r = await nlu.parse(text, lang, self.session.state)
        if r.intent == "unknown" or self._low_confidence(text, r.confidence):
            self.session.failed_hearings += 1
            await self.say(t("repeat", lang))
            return
        self.session.failed_hearings = 0
        if r.intent == "order_groceries":
            await self._order(r.slots.items)
        elif r.intent in ("find_app", "open_app") and r.slots.app:
            await self._open(r.slots.app, highlight=r.intent == "find_app")
        elif r.intent == "device_task" and planner.llm is not None:
            await self.set_state("RUNNING")
            # No `consent` here: the planner stops at any payment button (Blinkit orders use the scripted path).
            await planner.run(text, self.dev, self.session.id, lang=lang, speak=self.say, channel=self.channel,
                              session=self.session)
            await self.set_state("IDLE")
        else:
            await self.say(t("cant_do_yet", lang))

    async def _open(self, app: str, highlight: bool) -> None:
        lang, pkg = self.session.lang, KNOWN_APPS.get(app.casefold())
        await self.set_state("RUNNING")
        steps = find_app_steps(app, pkg, lang, self.channel) if highlight else [open_step(app, pkg, lang)]
        res = await execute(steps, self.dev, self.session.id, self.say, self.channel)
        if not res.ok:
            await self.say(t("app_not_found", lang, app=app) if "not installed" in res.reason else t("escalate", lang))
        await self.set_state("IDLE")

    async def _on_items(self, text: str) -> None:
        items = extract_items(text)
        if not items:
            await self.say(t("ask_items", self.session.lang))
            return
        await self._order(items)

    async def _order(self, items) -> None:
        lang = self.session.lang
        if not items:  # "order something for me": ask what, one question at a time
            await self.say(t("ask_items", lang))
            await self.set_state("ASK_ITEMS")
            return
        await self.set_state("RUNNING")
        res = await execute(blinkit.blinkit_order_steps(items, lang), self.dev, self.session.id, self.say, self.channel)
        if not res.ok:
            await self.say(t("escalate", lang))
            await self.set_state("IDLE")
            return
        self.cart = blinkit.cart_from_screen(res.last_screen, items)
        await self.send_cart()
        await self.say(self.cart.read_back(lang))
        await self.set_state("CART_REVIEW")

    async def _on_cart_reply(self, text: str) -> None:
        lang = self.session.lang
        assert self.cart is not None
        edit = self.cart.apply_edit(text)
        if edit.changed:
            await sync_cart_edit(self.dev, edit.op, edit.names, self.cart)
            self.cart = blinkit.cart_from_screen(await self.dev.get_screen(), self.cart.items())
            await self.send_cart()
            await self.say(t("cart_updated", lang) + " " + self.cart.read_back(lang))
            return
        await self.set_state("CONFIRM_PAYMENT")
        await self._on_consent(text)

    async def _on_consent(self, text: str) -> None:
        lang, s = self.session.lang, self.session
        yn = classify_yes_no(text, lang)
        if yn == "unclear":
            await self.say(self.cart.read_back(lang) if self.cart else t("repeat", lang))
            return
        if not require_spoken_consent(s, text, self.cart.total or 0 if self.cart else 0):
            await self.say(t("order_cancelled", lang))
            await self.set_state("IDLE")
            return
        total = self.cart.total if self.cart else None
        if total is None or needs_family_approval(total):  # amount unread from the screen -> family must approve
            await self.say(t("need_family_approval", lang))
            if not await wait_family_approval(s.id, total or 0, "Blinkit", channel=self.channel):
                await self.say(t("approval_denied", lang))
                await self.set_state("IDLE")
                return
        guard_single_payment(s)  # raises on a second attempt: never auto-retry
        res = await execute(blinkit.pay_steps(lang), self.dev, s.id, self.say, self.channel)
        await self.say(t("enter_pin_yourself", lang) if res.ok else t("escalate", lang))
        await self.set_state("IDLE")


async def sync_cart_edit(dev: DeviceDriver, op: str, names: list[str], cart: Cart) -> None:
    """Mirror a voice edit on Blinkit's cart screen: tap the row's '−'/'+' until the qty matches (best effort)."""
    for name in names:
        for _ in range(10):
            screen = await dev.get_screen()
            row = find_element(screen, name, clickable_first=False)
            if row is None:
                break
            y1, y2 = row.bounds[1], row.bounds[3]
            same_row = [e for e in screen.elements if e.clickable and not (e.bounds[3] < y1 - 40 or e.bounds[1] > y2 + 40)]
            minus = next((e for e in same_row if (e.text or e.desc).strip() in ("-", "−", "–", "Decrease", "Remove")), None)
            plus = next((e for e in same_row if (e.text or e.desc).strip() in ("+", "Increase", "Add")), None)
            want = cart.lines[name].qty if name in cart.lines else 0
            have = next((int(e.text) for e in same_row if e.text.strip().isdigit()), None)
            if have is None or have == want:
                break
            btn = minus if have > want else plus
            if btn is None:
                break
            await dev.tap(btn.id)
            await asyncio.sleep(0.4)


