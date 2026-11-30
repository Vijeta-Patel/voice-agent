"""LLM planner (C2d): full control of any app, one verified step at a time.

Loop (max_steps): get_screen -> LLM picks ONE tool -> say -> highlight -> SAFETY GATE -> act -> get_screen -> log_step.
The gate is plain code here, not a prompt: the LLM can ask, but it can never
  - tap a Pay / Place order / Confirm button directly (`is_payment_action`) -> must call request_payment,
  - get a payment through without `consent` (spoken yes) + family approval above the limit + single attempt,
  - type into a PIN / password field (`forbid_secret_entry`) -> the planner stops and tells the user.
Stop works between steps (`runtime.check`) and mid-LLM-call (the task is cancelled by `cancel_all`).
"""
import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from server.agent.llm import LLM, LLMError, get_llm
from server.agent.prompts import t
from server.agent.unexpected import PopupMemory, handle_unexpected_screen
from server.core.control import control
from server.core.events import bus, log_step
from server.core.models import Screen, Session, UIElement
from server.core.runtime import runtime
from server.core.safety import (
    PaymentBlocked,
    forbid_secret_entry,
    guard_single_payment,
    is_payment_action,
    needs_family_approval,
    wait_family_approval,
)
from server.devices.base import DeviceDriver, DeviceError

log = logging.getLogger("planner")

Speak = Callable[[str], Awaitable[None]]
Ask = Callable[[str], Awaitable[str | None]]  # ask the user one question, return their answer (None = no answer)
Consent = Callable[[float, str], Awaitable[bool]]  # speak amount + payee, True only for a clear spoken yes

LANG_NAMES = {"hi": "Hindi (Roman script, simple Hinglish is fine)", "en": "English", "mr": "Marathi",
              "ta": "Tamil", "te": "Telugu", "kn": "Kannada", "bn": "Bengali"}
SETTLE_SEC = 0.8  # let the UI finish animating before reading the screen again
MAX_ELEMENTS = 120

_SAY = {"type": "string", "description": "One short sentence, in the user's language, announcing this action."}
_EL = {"type": "string", "description": "Element id from the screen list, e.g. n17."}


def _tool(name: str, description: str, props: dict, required: list[str]) -> dict:
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": props, "required": required, "additionalProperties": False}}


TOOLS = [
    _tool("tap", "Tap an element (preferred) or a point. Not for payment buttons: use request_payment.",
          {"element_id": _EL, "x": {"type": "integer"}, "y": {"type": "integer"}, "say": _SAY}, ["say"]),
    _tool("type", "Type ASCII text into a text box (taps it first). Never PINs or passwords.",
          {"text": {"type": "string"}, "element_id": _EL, "submit": {"type": "boolean",
           "description": "Press Enter after typing (e.g. to search)."}, "say": _SAY}, ["text", "say"]),
    _tool("scroll", "Scroll the screen to reveal more content.",
          {"direction": {"type": "string", "enum": ["up", "down", "left", "right"]}, "say": _SAY}, ["direction", "say"]),
    _tool("open_app", "Open an installed app by its name (e.g. WhatsApp, YouTube) or package.",
          {"name": {"type": "string"}, "say": _SAY}, ["name", "say"]),
    _tool("back", "Press the Android Back button.", {"say": _SAY}, ["say"]),
    _tool("home", "Go to the home screen.", {"say": _SAY}, ["say"]),
    _tool("ask_user", "Ask the user ONE short question when a detail is missing or a choice is theirs.",
          {"question": {"type": "string", "description": "In the user's language."}}, ["question"]),
    _tool("request_payment", "The next tap moves money (Pay, Place order, Confirm payment). The system asks the "
          "user for a spoken yes and, above the limit, family approval, then taps it.",
          {"element_id": _EL, "amount": {"type": "number", "description": "Rupees, as shown on screen."},
           "payee": {"type": "string"}, "say": _SAY}, ["element_id", "amount", "payee", "say"]),
    _tool("done", "The goal is complete.", {"summary": {"type": "string",
          "description": "One or two short sentences for the user, in their language."}}, ["summary"]),
    _tool("fail", "The goal cannot be completed (login needed, app missing, error screen, unsure).",
          {"reason": {"type": "string", "description": "Short, simple, in the user's language."}}, ["reason"]),
]

SYSTEM = """You operate an Android phone for an elderly or first-time smartphone user in India.
Each turn you see the goal, what you already did, and the current screen as a list of UI elements.
Call exactly ONE tool per turn. Rules:
- Take the smallest next step towards the goal. Prefer element ids over x/y.
- Every action has a `say`: one short, plain sentence in the user's language announcing it (e.g. "Main YouTube khol raha hoon.").
- If the last action did not change the screen, try something different instead of repeating it.
- Never tap Pay / Place order / Confirm payment / Buy directly: call request_payment.
- To use an app (YouTube, Blinkit, WhatsApp...), ALWAYS call open_app first. Never open it as a website in a
  browser, and never type into the address bar of a page that is already open (it may be the user's chat page).
- Never tap ads: skip anything labelled "Ad", "Sponsored", "Promoted" or "Install", and anything that leads to an ad.
  Pick the first real result that matches the request (e.g. a video whose title fits, not a sponsored card).
- Never type a PIN, UPI PIN, OTP for a bank, or a password. If one is needed, call done and tell the user to enter it themselves.
- Login screens, error screens, or anything you are unsure about: call fail with a simple reason. Do not guess.
- When the goal is reached, call done."""


@dataclass
class PlanResult:
    ok: bool
    status: str  # done | fail | needs_user | payment_blocked | secret_field | max_steps | llm_error | no_llm
    summary: str = ""
    steps: int = 0
    history: list[str] = field(default_factory=list)


def render_screen(screen: Screen) -> str:
    lines = [f"package={screen.package} activity={screen.activity} size={screen.width}x{screen.height}"]
    shown = 0
    for e in screen.elements:
        label = (e.text or e.desc or "").strip().replace("\n", " ")[:80]
        if not (label or e.clickable or e.editable or e.scrollable):
            continue
        flags = [f for f, on in (("click", e.clickable), ("edit", e.editable), ("scroll", e.scrollable),
                                 ("password", e.password)) if on]
        rid = e.resource_id.rsplit("/", 1)[-1]
        lines.append(f"{e.id} {e.cls.rsplit('.', 1)[-1]} {json.dumps(label, ensure_ascii=False)}"
                     f"{' desc=' + json.dumps(e.desc[:60], ensure_ascii=False) if e.desc and e.desc != label else ''}"
                     f"{' rid=' + rid if rid else ''} bounds={list(e.bounds)} {','.join(flags)}")
        shown += 1
        if shown >= MAX_ELEMENTS:
            lines.append(f"... {len(screen.elements) - MAX_ELEMENTS} more elements not shown (scroll to see more)")
            break
    if shown == 0:
        lines.append("(no readable elements: the app may be loading, or draws its own UI)")
    return "\n".join(lines)


def element_at(screen: Screen, x: int, y: int) -> UIElement | None:
    """Smallest clickable element containing the point (falls back to any element)."""
    hits = [e for e in screen.elements if e.bounds[0] <= x <= e.bounds[2] and e.bounds[1] <= y <= e.bounds[3]]
    if not hits:
        return None
    area = lambda e: (e.bounds[2] - e.bounds[0]) * (e.bounds[3] - e.bounds[1])  # noqa: E731
    clickable = [e for e in hits if e.clickable] or hits
    return min(clickable, key=area)


def _signature(screen: Screen) -> tuple:
    return (screen.package, screen.activity, tuple((e.text, e.desc, e.bounds) for e in screen.elements[:60]))


def _looks_like_pin_screen(screen: Screen) -> bool:
    txt = re.sub(r"pin ?code", "", screen.visible_text().casefold())  # address "PIN code" is not a UPI PIN
    return any(w in txt for w in ("enter upi pin", "upi pin", "enter mpin", "enter your pin", "enter pin"))


class Planner:
    def __init__(self, llm: LLM | None = None) -> None:
        self._llm = llm

    @property
    def llm(self) -> LLM | None:
        return self._llm or get_llm()

    async def run(self, goal: str, device: DeviceDriver, sid: str, *, lang: str = "hi",
                  speak: Speak | None = None, channel: str | None = None, ask: Ask | None = None,
                  consent: Consent | None = None, session: Session | None = None,
                  max_steps: int = 25) -> PlanResult:
        llm = self.llm
        ch = channel or device.device_id
        say = speak or (lambda _t: asyncio.sleep(0))
        if llm is None:
            return PlanResult(ok=False, status="no_llm", summary="LLM key not set")
        session = session or Session(id=sid, lang=lang, device_id=device.device_id)
        history: list[str] = []
        memory = PopupMemory()
        blocked = 0
        last_sig = None
        stopped = await control.claim(device.device_id, sid)  # never two tasks fighting over one phone
        if stopped:
            history.append("stopped an earlier task that was still running on this phone")
        # The request names an app ("open YouTube...", "Blinkit pe..."): open it directly first. Opening by name is
        # unambiguous; leaving it to the LLM made it hunt through the home screen or type a URL into a browser.
        from server.agent.nlu.intent import APPS, _find_canon, _norm
        app = _find_canon(_norm(goal), APPS)
        if app:
            try:
                await say(t("announce_open", lang, app=app))
                await device.open_app(app)
                await asyncio.sleep(SETTLE_SEC * 2)
                history.append(f"opened the {app} app")
                await log_step(ch, t("announce_open", lang, app=app), f"open_app {app}", "ok",
                               await self._png(device), session_id=sid)
            except DeviceError as e:
                history.append(f"could not open {app}: {e}")
        for step in range(1, max_steps + 1):
            runtime.check(sid)
            await control.wait_if_paused(device.device_id)
            runtime.check(sid)
            screen = await device.get_screen()
            if _looks_like_pin_screen(screen):
                await say(t("enter_pin_yourself", lang))
                await log_step(ch, t("enter_pin_yourself", lang), "stop at PIN screen", "skipped", session_id=sid)
                return PlanResult(ok=True, status="secret_field", summary=t("enter_pin_yourself", lang),
                                  steps=step, history=history)
            changed = last_sig is None or _signature(screen) != last_sig
            if history and not changed:
                history[-1] += "  [screen did NOT change]"
            last_sig = _signature(screen)
            user = (f"Goal: {goal}\nUser's language: {LANG_NAMES.get(lang, lang)}\nStep {step} of {max_steps}.\n"
                    f"Done so far:\n" + ("\n".join(f"- {h}" for h in history[-15:]) or "- nothing yet") +
                    f"\n\nCurrent screen:\n{render_screen(screen)}")
            call, err = None, None
            for attempt in range(3):  # a hiccup (bad JSON, timeout) is retried quietly, not reported as a failure
                try:
                    call, err = await llm.choose(SYSTEM, user, TOOLS), None
                    break
                except LLMError as e:
                    err = e
                    log.warning("planner LLM error (attempt %d): %s", attempt + 1, e)
                    runtime.check(sid)
                    await asyncio.sleep(1.5)
            if err is not None:
                await log_step(ch, "", f"LLM error: {err}", "fail", session_id=sid)
                return PlanResult(ok=False, status="llm_error", summary=str(err), steps=step, history=history)
            runtime.check(sid)
            if call is None or not call.name:
                history.append("(no tool called; you must call exactly one tool)")
                continue
            a = call.args
            name = call.name
            if name == "done":
                summary = str(a.get("summary") or "")
                if summary:
                    await say(summary)
                await log_step(ch, summary, "done", "ok", await self._png(device), session_id=sid)
                return PlanResult(ok=True, status="done", summary=summary, steps=step, history=history)
            if name == "fail":
                reason = str(a.get("reason") or t("escalate", lang))
                await say(reason)
                await log_step(ch, reason, "fail", "fail", await self._png(device), session_id=sid)
                return PlanResult(ok=False, status="fail", summary=reason, steps=step, history=history)
            if name == "ask_user":
                q = str(a.get("question") or "")
                if ask is None:
                    await say(q)
                    await log_step(ch, q, "ask_user (no voice channel)", "skipped", session_id=sid)
                    return PlanResult(ok=False, status="needs_user", summary=q, steps=step, history=history)
                answer = await ask(q)
                history.append(f"asked user {q!r} -> answer {answer!r}")
                await log_step(ch, q, f"ask_user -> {answer!r}", "ok" if answer else "skipped", session_id=sid)
                continue

            spoken = str(a.get("say") or "")
            target = self._target(screen, a)
            if name == "tap" and (target is not None or a.get("x") is not None) and is_payment_action(screen, target):
                blocked += 1
                what = f"{target.id} {target.text!r}" if target else f"({a.get('x')},{a.get('y')})"
                history.append(f"BLOCKED tap on payment button {what}: use request_payment")
                await log_step(ch, "", f"blocked tap {what} (payment button)", "skipped",
                               session_id=sid)
                if blocked >= 3:
                    return PlanResult(ok=False, status="payment_blocked", summary=t("not_paid", lang),
                                      steps=step, history=history)
                continue
            if name == "request_payment":
                res = await self._payment(a, target, screen, device, session, lang, say, consent, ch, sid)
                if res is not None:
                    res.steps, res.history = step, history
                    return res
                history.append(f"payment of Rs {a.get('amount')} approved by the user and tapped")
                await asyncio.sleep(SETTLE_SEC)
                continue
            if name == "type":
                try:
                    forbid_secret_entry(target, screen)
                except PaymentBlocked:
                    await say(t("enter_pin_yourself", lang))
                    await log_step(ch, t("enter_pin_yourself", lang), "refused to type into a PIN/password field",
                                   "skipped", session_id=sid)
                    return PlanResult(ok=True, status="secret_field", summary=t("enter_pin_yourself", lang),
                                      steps=step, history=history)

            # ---- announce -> highlight -> act -> verify -> log ----
            if spoken:
                await say(spoken)
            if target is not None:
                await self._highlight(device, target, ch)
            runtime.check(sid)
            await control.wait_if_paused(device.device_id)
            runtime.check(sid)
            label = self._label(name, a, target)
            result = "ok"
            try:
                await self._act(device, name, a, target)
            except DeviceError as e:
                result = "fail"
                history.append(f"{label} -> FAILED: {e}")
                await asyncio.sleep(0.3)
                fix = await handle_unexpected_screen(await device.get_screen(), device, memory)
                if fix.handled:
                    history.append(f"dismissed a {fix.kind} popup ({fix.action})")
            else:
                history.append(label)
            await asyncio.sleep(SETTLE_SEC)
            await log_step(ch, spoken, label, result, await self._png(device), session_id=sid)
        await say(t("escalate", lang))
        return PlanResult(ok=False, status="max_steps", summary=t("escalate", lang), steps=max_steps, history=history)

    # ---- helpers ----
    @staticmethod
    def _target(screen: Screen, a: dict) -> UIElement | None:
        eid = a.get("element_id")
        if eid:
            return screen.get(str(eid))
        if a.get("x") is not None and a.get("y") is not None:
            return element_at(screen, int(a["x"]), int(a["y"]))
        return None

    @staticmethod
    def _focused_editable(screen: Screen) -> UIElement | None:
        return next((e for e in screen.elements if e.editable), None)

    @staticmethod
    def _label(name: str, a: dict, target: UIElement | None) -> str:
        what = (target.text or target.desc or target.id) if target else ""
        if name == "tap":
            return f"tap {what}" if target else f"tap ({a.get('x')},{a.get('y')})"
        if name == "type":
            return f"type {a.get('text')!r}" + (f" into {what}" if what else "")
        if name == "scroll":
            return f"scroll {a.get('direction')}"
        if name == "open_app":
            return f"open_app {a.get('name')}"
        return name

    @staticmethod
    async def _act(device: DeviceDriver, name: str, a: dict, target: UIElement | None) -> None:
        if name == "tap":
            if target is not None:
                await device.tap(target.id)
            elif a.get("x") is not None and a.get("y") is not None:
                await device.tap((int(a["x"]), int(a["y"])))
            else:
                raise DeviceError("tap needs element_id or x,y")
        elif name == "type":
            text = str(a.get("text") or "")
            if target is not None:
                await device.tap(target.id)
                await asyncio.sleep(0.3)
            await device.type(text, None)
            if a.get("submit"):
                await _press_enter(device)
        elif name == "scroll":
            await device.scroll(a.get("direction") or "down")
        elif name == "open_app":
            await device.open_app(str(a.get("name") or ""))
        elif name == "back":
            await device.back()
        elif name == "home":
            await device.home()
        else:
            raise DeviceError(f"unknown tool {name!r}")

    async def _payment(self, a: dict, target: UIElement | None, screen: Screen, device: DeviceDriver,
                       session: Session, lang: str, say: Speak, consent: Consent | None,
                       ch: str, sid: str) -> PlanResult | None:
        """None = paid tap done, continue planning. Otherwise the plan ends here."""
        try:
            amount = float(a.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0.0
        payee = str(a.get("payee") or "")
        if session.payment_attempted:  # never a second payment in one session, never ask twice
            await log_step(ch, "", "second payment refused (already attempted once)", "skipped", session_id=sid)
            return PlanResult(ok=False, status="payment_blocked", summary=t("not_paid", lang))
        if target is None or not target.clickable and not target.cls.endswith("Button"):
            return PlanResult(ok=False, status="fail", summary=t("escalate", lang))
        if consent is None:
            # Dashboard tasks have no voice channel to the parent: never pay from here.
            msg = t("payment_needs_voice", lang)
            await say(msg)
            await log_step(ch, msg, f"payment Rs {amount:g} to {payee} not attempted (no spoken yes possible)",
                           "skipped", session_id=sid)
            return PlanResult(ok=False, status="payment_blocked", summary=msg)
        session.state = "CONFIRM_PAYMENT"
        if not await consent(amount, payee):
            await say(t("not_paid", lang))
            await log_step(ch, t("not_paid", lang), f"payment Rs {amount:g}: user said no", "skipped", session_id=sid)
            return PlanResult(ok=False, status="payment_blocked", summary=t("not_paid", lang))
        if needs_family_approval(amount):
            await say(t("need_family_approval", lang))
            if not await wait_family_approval(sid, amount, payee, channel=ch):
                await say(t("approval_denied", lang))
                return PlanResult(ok=False, status="payment_blocked", summary=t("approval_denied", lang))
        try:
            guard_single_payment(session)
        except PaymentBlocked:
            return PlanResult(ok=False, status="payment_blocked", summary=t("not_paid", lang))
        runtime.check(sid)
        spoken = str(a.get("say") or "")
        if spoken:
            await say(spoken)
        await self._highlight(device, target, ch)
        await device.tap(target.id)
        await asyncio.sleep(SETTLE_SEC)
        await log_step(ch, spoken, f"pay Rs {amount:g} to {payee} (spoken yes)", "ok", await self._png(device),
                       session_id=sid)
        return None

    @staticmethod
    async def _highlight(device: DeviceDriver, target: UIElement, ch: str) -> None:
        try:
            await device.highlight(target.bounds)
        except DeviceError:
            pass
        await bus.publish(ch, {"type": "highlight", "bounds": list(target.bounds)})

    @staticmethod
    async def _png(device: DeviceDriver) -> bytes | None:
        try:
            return await device.screenshot()
        except DeviceError:
            return None


async def _press_enter(device: DeviceDriver) -> None:
    shell = getattr(device, "_shell", None)
    if shell is not None:
        await shell("input", "keyevent", "66")
    elif hasattr(device, "calls"):  # FakeDriver
        device.calls.append(("enter",))


planner = Planner()
