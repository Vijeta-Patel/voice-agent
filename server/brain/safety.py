"""Safety gate. Plain code; the LLM can never bypass it (owner: Vijeta)."""
import asyncio
import logging
import re

from ..config import get_settings
from ..events import bus
from ..models import ApprovalNeededEvent, Screen, Session, StateEvent, UIElement
from .nlu.rules import classify_yes_no
from .runtime import runtime

log = logging.getLogger("safety")


class PaymentBlocked(RuntimeError):
    pass


_PAY_WORDS = re.compile(
    r"\b(pay|pay now|proceed to pay|place order|confirm( payment| order)?|make payment|buy now|"
    r"bhugtan|bhugtaan|bharein|भुगतान|भरें|पे करें)\b",
    re.IGNORECASE,
)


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
    """Does tapping `target` move money? The planner's taps on these must go through the gate."""
    if target is None:
        return False
    label = f"{target.text} {target.desc} {target.resource_id.rsplit('/', 1)[-1].replace('_', ' ')}"
    return bool(_PAY_WORDS.search(label))


def forbid_secret_entry(target: UIElement | None) -> None:
    """The agent never types into password/PIN fields."""
    if target is None:
        return
    label = f"{target.text} {target.desc} {target.resource_id}".casefold()
    if target.password or any(w in label for w in ("password", "upi pin", "mpin", " pin", "passcode")):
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
