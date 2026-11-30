"""skills.electricity_bill (Flow 1, no-LLM fallback). Drives the demo bill portal (GET /demo/bill) in the
device browser. Two halves so the payment can only happen after the safety gate:
  fetch_steps -> read_bill(screen) -> [consent, approval, guard_single_payment] -> pay_steps(otp) -> read_receipt
"""
import re
from dataclasses import dataclass

from server.agent.nlu.numbers import group_digits_for_speech
from server.agent.prompts import t
from server.agent.skills.base import Step
from server.agent.skills.common import (
    has_text,
    open_url,
    parse_amounts,
    screen_field,
    tap_step,
    type_step,
)
from server.core.config import get_settings
from server.core.models import Screen


@dataclass
class Bill:
    provider: str
    amount: float
    due: str


def bill_url() -> str:
    return get_settings().bill_site_url


def fetch_steps(consumer_no: str, lang: str, url: str | None = None) -> list[Step]:
    url = url or bill_url()
    return [
        Step(say=t("announce_open", lang, app="bill website" if lang == "en" else "bill ki website"),
             action=lambda d: open_url(d, url), expect=has_text("Consumer number"), label=f"open {url}"),
        type_step(group_digits_for_speech(consumer_no), "Consumer number", consumer_no,
                  has_text(consumer_no[-4:]), lang),
        tap_step("Fetch bill", ("Fetch bill",), has_text("Amount", "valid consumer"), lang),
    ]


def read_bill(screen: Screen) -> Bill | None:
    amount_txt = screen_field(screen, "Amount")
    amounts = parse_amounts(amount_txt or "") or parse_amounts(screen.visible_text())
    if not amounts:
        return None
    return Bill(provider=screen_field(screen, "Provider") or "", amount=amounts[0],
                due=screen_field(screen, "Due date") or "")


def pay_steps(otp: str, lang: str) -> list[Step]:
    """Only after require_spoken_consent (+ family approval above the limit) + guard_single_payment."""
    return [
        tap_step("Pay now", ("Pay now",), has_text("OTP"), lang),
        type_step("OTP", "Enter OTP", otp, has_text(otp), lang),
        tap_step("Confirm payment", ("Confirm payment",), has_text("Reference ID", "Invalid OTP"), lang),
    ]


def read_receipt(screen: Screen) -> str | None:
    ref = screen_field(screen, "Reference ID")
    if ref:
        return ref
    m = re.search(r"Reference ID:?\s*(\w+)", screen.visible_text())
    return m.group(1) if m else None
