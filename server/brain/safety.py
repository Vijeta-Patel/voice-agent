"""Safety gate (contract signatures, Phase 0). Plain code; the LLM can never bypass it.
Bodies marked TODO(phase 2) are implemented in Phase 2 (owner: Vijeta)."""
import re

from ..config import get_settings
from ..models import Screen, Session, UIElement
from .nlu.rules import classify_yes_no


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


async def cancel_all(session_id: str) -> None:
    """Stop/cancel from voice or dashboard. TODO(phase 2): cancel task, timers, TTS; release device; publish."""
    raise NotImplementedError
