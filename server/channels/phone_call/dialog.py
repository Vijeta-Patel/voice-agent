"""Dialog state machine (C2b) for Flow 1: a keypad-phone caller pays the electricity bill.

on_utterance order (requirements 8.3): stop check -> busy check -> confidence check -> state dispatch -> reply.

  GREET -> ASK_TASK -> ASK_CONSUMER_NO -> CONFIRM_NUMBER --no--> ASK_NUMBER_CHUNK (3 digits at a time)
        -> FETCHING (Redroid: open bill site, read provider/amount/due) -> CONFIRM_PAYMENT (spoken yes)
        -> [WAIT_APPROVAL above PAYMENT_APPROVAL_LIMIT: dashboard Approve] -> ASK_OTP -> PAYING -> DONE (SMS)

Never acts on a guess: low confidence -> ask again; after 2 failures -> yes/no questions only.
The payment goes through the safety gate (require_spoken_consent, wait_family_approval, guard_single_payment).
"""
import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Protocol

from server.agent.execute import execute
from server.agent.nlu.intent import nlu
from server.agent.nlu.lang import detect_language
from server.agent.nlu.numbers import (
    amount_to_speech,
    group_digits_for_speech,
    normalize_spoken_number,
)
from server.agent.nlu.rules import classify_yes_no, is_stop_command
from server.agent.prompts import t
from server.agent.skills import electricity_bill as eb
from server.core.config import get_settings
from server.core.control import control
from server.core.events import bus
from server.core.models import ApprovalNeededEvent, Session, StateEvent
from server.core.runtime import Cancelled, runtime
from server.core.safety import (
    cancel_all,
    guard_single_payment,
    needs_family_approval,
    require_spoken_consent,
    wait_family_approval,
)
from server.devices.base import DeviceDriver
from server.notify.sms import format_callback, format_receipt, get_sms

log = logging.getLogger("dialog")

INPUT_STATES = {"ASK_TASK", "ASK_CONSUMER_NO", "CONFIRM_NUMBER", "ASK_NUMBER_CHUNK", "CONFIRM_PAYMENT", "ASK_OTP"}
# "bas" alone while reading digits means "that's all" (rules.is_stop_command(expecting_digits=True)).
_DONE_WORDS = re.compile(r"\b(ho gaya|ho gya|hogaya|done|that'?s all|finished|khatam|poora|pura|itna hi|bas)\b|"
                         r"हो गया|पूरा|बस", re.I)
DIGIT_STATES = {"ASK_CONSUMER_NO", "ASK_NUMBER_CHUNK", "ASK_OTP"}
MIN_CONSUMER_DIGITS = 6


class CallIO(Protocol):
    async def say(self, text: str, lang: str) -> None: ...
    async def hangup(self, text: str, lang: str) -> None: ...


class DeviceUnavailable(RuntimeError):
    pass


class BillService(Protocol):
    channel: str | None

    async def fetch(self, consumer_no: str, lang: str) -> eb.Bill | None: ...
    async def pay(self, otp: str, lang: str) -> tuple[str | None, str]: ...  # (reference, "paid"|"invalid_otp"|"error")
    async def close(self) -> None: ...


class ScriptedBillService:
    """Bill fetch + pay with the scripted skill on a leased device (Redroid by default)."""

    def __init__(self, sid: str, speak: Callable[[str], Awaitable[None]],
                 lease: Callable[[str], Awaitable[DeviceDriver]], release: Callable[[str], Awaitable[None]]) -> None:
        self.sid, self.speak, self._lease, self._release = sid, speak, lease, release
        self.dev: DeviceDriver | None = None
        self.channel: str | None = None
        self.closed = False

    async def _device(self) -> DeviceDriver:
        if self.dev is None:
            try:
                self.dev = await self._lease(self.sid)
            except Exception as e:  # noqa: BLE001 - NoFreeDevice, DeviceError, adb missing
                raise DeviceUnavailable(str(e)) from e
            if self.closed:  # caller hung up while the lease was in progress: give it straight back
                await self._release(self.sid)
                self.dev = None
                raise DeviceUnavailable("call ended")
            self.channel = self.dev.device_id
            control.bind(self.dev.device_id, self.sid)
        return self.dev

    async def fetch(self, consumer_no: str, lang: str) -> eb.Bill | None:
        dev = await self._device()
        res = await execute(eb.fetch_steps(consumer_no, lang), dev, self.sid, self.speak, self.channel)
        if not res.ok or res.last_screen is None:
            return None
        return eb.read_bill(res.last_screen)

    async def pay(self, otp: str, lang: str) -> tuple[str | None, str]:
        dev = await self._device()
        res = await execute(eb.pay_steps(otp, lang), dev, self.sid, self.speak, self.channel)
        screen = res.last_screen
        ref = eb.read_receipt(screen) if screen is not None else None
        if ref:
            return ref, "paid"
        if screen is not None and "invalid otp" in screen.visible_text().casefold():
            return None, "invalid_otp"
        return None, "error"

    async def close(self) -> None:
        self.closed = True
        if self.dev is not None:
            control.unbind(self.dev.device_id, self.sid)
            try:
                await self._release(self.sid)
            except Exception as e:  # noqa: BLE001
                log.warning("release %s: %r", self.sid, e)
            self.dev = None


class Dialog:
    def __init__(self, session: Session, io: CallIO, bills: BillService, caller: str = "",
                 channel: str = "calls") -> None:
        self.s, self.io, self.bills = session, io, bills
        self.caller = caller
        self.channel = channel  # dashboard "calls" channel; the leased device channel gets the step log
        self.task: asyncio.Task | None = None
        self.digits = ""  # consumer number being collected
        self.bill: eb.Bill | None = None
        self.ended = False
        self.last_question = ""

    # ---- small helpers ----
    @property
    def lang(self) -> str:
        return self.s.lang

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def expecting_input(self) -> bool:
        return not self.ended and not self.busy and self.s.state in INPUT_STATES

    async def say(self, text: str, question: bool = False) -> None:
        if question:
            self.last_question = text
        await self.io.say(text, self.lang)

    async def set_state(self, state: str) -> None:
        self.s.state = state
        for ch in {self.channel, self.bills.channel} - {None}:
            await bus.publish(ch, StateEvent(state=state))

    async def end(self, text: str) -> None:
        if self.ended:
            return
        self.ended = True
        await self.set_state("DONE")
        await self.io.hangup(text, self.lang)
        await self.bills.close()

    # ---- entry points ----
    async def start(self) -> None:
        await self.set_state("GREET")
        await self.say(t("greet", self.lang), question=True)
        await self.set_state("ASK_TASK")

    async def stop(self) -> None:
        """'ruko' / Stop: halt the running step, keep the call, go back to the start."""
        await cancel_all(self.s.id, self.bills.channel or self.channel)
        runtime.reset(self.s.id)
        await self.say(t("stopped", self.lang))
        if self.s.payment_attempted:
            # A payment may or may not have gone through: never retry, never leave the caller stuck in PAYING.
            await self.end(t("escalate", self.lang))
            return
        self.digits, self.bill = "", None
        await self.set_state("ASK_TASK")
        await self.say(t("ask_task_options", self.lang), question=True)

    async def on_utterance(self, text: str, confidence: float | None = None) -> None:
        text = (text or "").strip()
        if self.ended:
            return
        if is_stop_command(text, expecting_digits=self.s.state in DIGIT_STATES):
            await self.stop()
            return
        if self.busy:
            await self.say(t("busy", self.lang))
            return
        self.task = runtime.attach_task(self.s.id, asyncio.create_task(self._handle(text, confidence)))

    async def on_silence_reprompt(self) -> None:
        if self.expecting_input:
            await self.say(t("silence_reprompt", self.lang) + (" " + self.last_question if self.last_question else ""))

    async def on_silence_hangup(self) -> None:
        if self.ended:
            return
        if self.caller:
            await get_sms().send(self.caller, format_callback(self.lang))
        await self.end(t("goodbye_silence", self.lang))

    async def close(self) -> None:
        """Call ended (caller hung up): stop everything, release the device."""
        self.ended = True
        await cancel_all(self.s.id, self.bills.channel or self.channel)
        await self.bills.close()

    # ---- dispatch ----
    def _low_confidence(self, text: str, confidence: float | None) -> bool:
        if confidence is not None and confidence < get_settings().stt_confidence_threshold:
            return True
        return len(text) < 2

    async def _handle(self, text: str, confidence: float | None) -> None:
        try:
            if self._low_confidence(text, confidence):
                await self.on_low_confidence()
                return
            handler = {
                "ASK_TASK": self._on_task,
                "ASK_CONSUMER_NO": self._on_consumer_no,
                "CONFIRM_NUMBER": self._on_confirm_number,
                "ASK_NUMBER_CHUNK": self._on_chunk,
                "CONFIRM_PAYMENT": self._on_consent,
                "ASK_OTP": self._on_otp,
            }.get(self.s.state)
            if handler is None:
                await self.say(t("busy", self.lang))
                return
            await handler(text)
        except Cancelled:
            pass
        except DeviceUnavailable as e:
            log.warning("dialog %s: device unavailable: %s", self.s.id, e)
            await self.end(t("device_unavailable", self.lang))
        except Exception as e:  # noqa: BLE001 - DeviceError, PaymentBlocked, anything: never leave the caller in silence
            log.warning("dialog %s failed: %r", self.s.id, e)
            await self.end(t("escalate", self.lang))

    async def on_low_confidence(self) -> None:
        """Ask again; after 2 failures switch to yes/no questions (or 3-digit chunks for numbers)."""
        self.s.failed_hearings += 1
        if self.s.failed_hearings < 2:
            await self.say(t("repeat", self.lang) + (" " + self.last_question if self.last_question else ""))
            return
        await self._fallback_question()

    async def _fallback_question(self) -> None:
        self.s.yes_no_mode = True
        if self.s.state == "ASK_TASK":
            await self.say(t("yes_no_only", self.lang, question=t("ask_pay_bill_yes_no", self.lang)), question=True)
        elif self.s.state in ("ASK_CONSUMER_NO",):
            await self._start_chunks()
        else:
            await self.say(t("repeat", self.lang) + " " + self.last_question)

    async def ask_next_slot(self) -> None:
        """One question at a time: the first missing slot for pay_bill."""
        if not self.digits:
            await self.set_state("ASK_CONSUMER_NO")
            await self.say(t("ask_consumer_no", self.lang), question=True)
            return
        await self.set_state("CONFIRM_NUMBER")
        await self.say(t("confirm_number", self.lang, digits=group_digits_for_speech(self.digits)), question=True)

    # ---- states ----
    async def _on_task(self, text: str) -> None:
        if self.s.yes_no_mode:
            yn = classify_yes_no(text, self.lang)
            if yn == "yes":
                self.s.failed_hearings, self.s.yes_no_mode = 0, False
                self.s.intent = "pay_bill"
                await self.ask_next_slot()
            elif yn == "no":
                await self.end(t("goodbye", self.lang))
            else:
                await self.say(t("repeat", self.lang) + " " + t("ask_pay_bill_yes_no", self.lang))
            return
        lang = detect_language(text, self.lang)
        r = await nlu.parse(text, lang, self.s.state)
        if r.intent != "unknown":  # switch language only on an understood reply, not on noise like "aaa"
            self.s.lang = lang
        if r.intent == "pay_bill":
            self.s.intent, self.s.failed_hearings = "pay_bill", 0
            self.s.slots = r.slots
            if r.slots.consumer_no and len(r.slots.consumer_no) >= MIN_CONSUMER_DIGITS:
                self.digits = r.slots.consumer_no
            await self.ask_next_slot()
        elif r.intent == "unknown" or r.confidence < 0.6:
            if self.s.failed_hearings:
                await self.on_low_confidence()
            else:  # first miss: one question, two options
                self.s.failed_hearings += 1
                await self.say(t("ask_task_options", self.lang), question=True)
        else:  # a phone call can only pay the bill (ordering etc. needs a smartphone)
            self.s.yes_no_mode = True
            await self.say(t("call_bill_only", self.lang), question=True)

    async def _on_consumer_no(self, text: str) -> None:
        r = await nlu.parse(text, self.lang, "ASK_CONSUMER_NO")
        digits = r.slots.consumer_no or ""
        if len(digits) < MIN_CONSUMER_DIGITS:  # "no digits when digits are expected" = low confidence
            self.s.failed_hearings += 1
            if self.s.failed_hearings >= 2:
                await self._start_chunks()
            else:
                await self.say(t("repeat", self.lang) + " " + t("ask_consumer_no", self.lang), question=True)
            return
        self.s.failed_hearings = 0
        self.digits = digits
        await self.ask_next_slot()

    async def _start_chunks(self) -> None:
        self.digits = ""
        self.s.failed_hearings = 0
        await self.set_state("ASK_NUMBER_CHUNK")
        await self.say(t("ask_number_chunk", self.lang), question=True)

    async def _on_confirm_number(self, text: str) -> None:
        yn = classify_yes_no(text, self.lang)
        if yn == "yes":
            self.s.slots.consumer_no = self.digits
            await self._fetch()
        elif yn == "no":
            await self._start_chunks()
        else:
            await self.say(t("confirm_number", self.lang, digits=group_digits_for_speech(self.digits)), question=True)

    async def _on_chunk(self, text: str) -> None:
        done = bool(_DONE_WORDS.search(text))
        chunk = normalize_spoken_number(text, self.lang)
        if chunk:
            self.digits += chunk
        if done and len(self.digits) >= MIN_CONSUMER_DIGITS:
            await self.ask_next_slot()
            return
        if not chunk:
            await self.say(t("repeat", self.lang) + " " + t("ask_next_chunk_done", self.lang), question=True)
            return
        await self.say(f"{group_digits_for_speech(chunk)}. " + t("ask_next_chunk_done", self.lang), question=True)

    async def _fetch(self) -> None:
        await self.set_state("FETCHING")
        await self.say(t("wait_fetching", self.lang))
        bill = await self.bills.fetch(self.digits, self.lang)
        if self.bills.channel and self.bills.channel != self.channel:
            from server.channels.phone_call import tts
            tts.add_channel(self.s.id, self.bills.channel)
        if bill is None:
            self.digits = ""
            await self.set_state("ASK_CONSUMER_NO")
            await self.say(t("bill_not_found", self.lang), question=True)
            return
        self.bill = bill
        self.s.pending_approval = bill.amount
        await self.set_state("CONFIRM_PAYMENT")
        amount = amount_to_speech(bill.amount, self.lang)
        await self.say(t("read_bill", self.lang, provider=bill.provider or "bijli", amount=amount, due=bill.due or "-"))
        await self.say(t("ask_consent", self.lang, amount=amount), question=True)

    async def _on_consent(self, text: str) -> None:
        assert self.bill is not None
        yn = classify_yes_no(text, self.lang)
        if yn == "unclear":
            await self.say(t("ask_consent", self.lang, amount=amount_to_speech(self.bill.amount, self.lang)),
                           question=True)
            return
        if not require_spoken_consent(self.s, text, self.bill.amount):
            await self.end(t("not_paid", self.lang) + " " + t("goodbye", self.lang))
            return
        if needs_family_approval(self.bill.amount):
            await self.set_state("WAIT_APPROVAL")
            await self.say(t("need_family_approval", self.lang))
            if self.bills.channel and self.bills.channel != self.channel:  # the calls panel shows it too
                await bus.publish(self.channel, ApprovalNeededEvent(amount=self.bill.amount, payee=self.bill.provider,
                                                                    session_id=self.s.id))
            ok = await wait_family_approval(self.s.id, self.bill.amount, self.bill.provider,
                                            channel=self.bills.channel or self.channel)
            if not ok:
                await self.end(t("approval_denied", self.lang))
                return
        await self.set_state("ASK_OTP")
        await self.say(t("ask_otp", self.lang), question=True)

    async def _on_otp(self, text: str) -> None:
        assert self.bill is not None
        r = await nlu.parse(text, self.lang, "ASK_OTP")
        otp = r.slots.otp or ""
        if not 4 <= len(otp) <= 8:
            await self.say(t("repeat", self.lang) + " " + t("ask_otp", self.lang), question=True)
            return
        guard_single_payment(self.s)  # raises on any second attempt: never auto-retry
        await self.set_state("PAYING")
        ref, status = await self.bills.pay(otp, self.lang)
        if status == "paid" and ref:
            if self.caller:
                await get_sms().send(self.caller, format_receipt(self.bill.amount, ref, self.lang,
                                                                 payee=self.bill.provider))
            spoken_ref = group_digits_for_speech(ref) if ref.isdigit() else " ".join(ref)
            await self.say(t("paid", self.lang, ref=spoken_ref))
            await self.end(t("goodbye", self.lang))
        elif status == "invalid_otp":
            await self.end(t("otp_invalid", self.lang))
        else:
            await self.end(t("escalate", self.lang))
