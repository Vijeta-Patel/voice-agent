"""SMS: Twilio when keys are set, otherwise a mock outbox (shown on the dashboard, channel "sms")."""
import logging
from datetime import date
from typing import Protocol

import httpx

from ..brain.nlu.numbers import indian_grouping
from ..config import get_settings
from ..events import bus
from ..models import now_iso

log = logging.getLogger("sms")


class SMSSender(Protocol):
    kind: str
    async def send(self, to: str, text: str) -> dict: ...


class MockSMS:
    kind = "mock"

    def __init__(self) -> None:
        self.outbox: list[dict] = []

    async def send(self, to: str, text: str) -> dict:
        msg = {"type": "sms", "ts": now_iso(), "to": to, "text": text, "status": "mock"}
        self.outbox.append(msg)
        await bus.publish("sms", msg)
        log.info("mock SMS to %s: %s", to, text)
        return msg


class TwilioSMS:
    kind = "twilio"

    def __init__(self, sid: str, token: str, from_: str) -> None:
        self.sid, self.token, self.from_ = sid, token, from_

    async def send(self, to: str, text: str) -> dict:
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.sid}/Messages.json"
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.post(url, data={"To": to, "From": self.from_, "Body": text}, auth=(self.sid, self.token))
            status = "sent" if r.status_code in (200, 201) else f"error {r.status_code}"
            if status != "sent":
                log.warning("twilio SMS failed: %s %s", r.status_code, r.text[:200])
        except httpx.HTTPError as e:  # an SMS failure must never break the call (payment already done)
            status = "error network"
            log.warning("twilio SMS failed: %r", e)
        msg = {"type": "sms", "ts": now_iso(), "to": to, "text": text, "status": status}
        await bus.publish("sms", msg)
        return msg


_mock = MockSMS()


def get_sms() -> SMSSender:
    s = get_settings()
    if s.twilio_enabled:
        return TwilioSMS(s.twilio_account_sid, s.twilio_auth_token, s.twilio_phone_number)
    return _mock


def format_receipt(amount: float, ref: str, lang: str = "hi", on: date | None = None, payee: str = "") -> str:
    d = (on or date.today()).strftime("%d-%m-%Y")
    amt = f"Rs {indian_grouping(int(round(amount)))}"
    if lang == "hi":
        return f"Bhugtan safal: {amt}{' ' + payee if payee else ''}, {d}. Ref: {ref}. - Phone Sahayak"
    return f"Payment successful: {amt}{' to ' + payee if payee else ''} on {d}. Ref: {ref}. - Phone Sahayak"


def format_callback(lang: str = "hi") -> str:
    if lang == "hi":
        return "Phone Sahayak: aapki call beech mein ruk gayi. Jab chahein dobara call kijiye."
    return "Phone Sahayak: your call ended before we finished. Call again anytime."
