"""Safety gate. Plain code; the LLM can never bypass it (owner: Vijeta)."""
import asyncio
import logging
import re

from server.agent.nlu.rules import classify_yes_no
from server.core.config import get_settings
from server.core.events import bus
from server.core.models import (
    ApprovalNeededEvent,
    Screen,
    Session,
    StateEvent,
    UIElement,
)
from server.core.runtime import runtime

log = logging.getLogger("safety")


class PaymentBlocked(RuntimeError):
    pass


_PAY_WORDS = re.compile(
    r"\b(pay|payment|pay now|proceed to pay(ment)?|place (your )?order|order now|confirm( payment| order| and pay)?|"
    r"make payment|buy now|checkout|check out|send money|recharge( now)?|book now|transfer money|"
    r"bhugtan|bhugtaan|bharein|paise bhejo)\b"
    r"|भुगतान|भरें|पे करें|पेमेंट|ऑर्डर करें|पैसे भेजें",  # Devanagari: no \b (vowel signs break word boundaries)
    re.IGNORECASE,
)


def _inside(inner: UIElement, outer: UIElement) -> bool:
    a, b = inner.bounds, outer.bounds
    return inner is not outer and a != (0, 0, 0, 0) and b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]


def needs_family_approval(amount: float) -> bool:
    return amount > get_settings().payment_approval_limit


def require_spoken_consent(session: Session, last_utterance: str, amount: float) -> bool:
    """True only for a clear spoken yes, given in reply to a prompt that stated this exact amount.
    The caller must have spoken t('ask_consent', amount=...) for `amount` immediately before."""
    if session.cancelled or session.state != "CONFIRM_PAYMENT":
        return False
    return classify_yes_no(last_utterance, session.lang) == "yes"


def guard_single_payment(session: Session) -> None:
    """Never retry a payment automatically."""
    if session.payment_attempted:
        raise PaymentBlocked("payment already attempted in this session; not retrying")
    session.payment_attempted = True


def is_payment_action(screen: Screen, target: UIElement | None) -> bool:
    """Does tapping `target` move money? The planner's, MCP's and take-over taps on these must go through the gate.
    Reads the element's own labels AND the labels drawn inside it (apps often put "Pay ₹500" on a child view).
    `target=None` means a coordinate tap that hit no known element: refused if any payment words are on screen."""
    if target is None:
        return bool(_PAY_WORDS.search(screen.visible_text()))
    parts = [target.text, target.desc, target.resource_id.rsplit("/", 1)[-1].replace("_", " ")]
    parts += [f"{e.text} {e.desc}" for e in screen.elements if _inside(e, target)]
    return bool(_PAY_WORDS.search(" ".join(parts)))


_PIN_CODE = re.compile(r"pin ?code|postal|zip", re.IGNORECASE)  # address fields, not secrets


def forbid_secret_entry(target: UIElement | None, screen: Screen | None = None) -> None:
    """The agent never types into password/PIN fields. With no target (typing into whatever has focus),
    every text box on `screen` is checked, so focus can't land on a PIN box unnoticed."""
    if target is None:
        for e in (screen.elements if screen else []):
            if e.editable:
                forbid_secret_entry(e)
        return
    label = f" {target.text} {target.desc} {target.resource_id}".casefold()
    if _PIN_CODE.search(label) and not target.password:
        return
    if target.password or any(w in label for w in ("password", "upi pin", "mpin", " pin", "passcode", "_pin", "/pin")):
        raise PaymentBlocked("refusing to type into a password/PIN field")


async def wait_family_approval(session_id: str, amount: float, payee: str = "",
                               channel: str | None = None, timeout: float = 120) -> bool:
    """Show Approve on the dashboard and wait. Timeout, Reject or Stop -> False (no payment)."""
    fut = runtime.new_approval(session_id)
    ch = channel or session_id
    await bus.publish(ch, ApprovalNeededEvent(amount=amount, payee=payee, session_id=session_id))
    try:
        approved = await asyncio.wait_for(fut, timeout)
    except asyncio.TimeoutError:
        runtime.resolve_approval(session_id, False)
        approved = False
    await bus.publish(ch, StateEvent(state="approved" if approved else "approval_denied"))
    return approved


async def cancel_all(session_id: str, channel: str | None = None) -> None:
    """Stop/cancel from voice or dashboard: cancel tasks, timers, TTS, release the device, publish.
    Every hook is registered through `runtime.on_cancel`; see brain/runtime.py."""
    n = await runtime.cancel(session_id)
    log.info("cancel_all %s: %d task(s) cancelled", session_id, n)
    await bus.publish(channel or session_id, StateEvent(state="cancelled"))
