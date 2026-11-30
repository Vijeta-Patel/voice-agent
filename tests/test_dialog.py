"""Flow 1 Dialog end to end with a fake call line and a fake bill service (no Twilio, no Redroid)."""
import asyncio

from server.agent.skills.electricity_bill import Bill
from server.channels.phone_call.dialog import (
    DeviceUnavailable,
    Dialog,
    ScriptedBillService,
)
from server.core.config import get_settings
from server.core.models import Session
from server.core.runtime import runtime
from server.devices.base import FakeDriver
from server.notify import sms as sms_mod


class FakeIO:
    def __init__(self):
        self.said, self.hung = [], None

    async def say(self, text, lang):
        self.said.append(text)

    async def hangup(self, text, lang):
        self.hung = text


class FakeBills:
    channel = "redroid-test"

    def __init__(self, amount=1240.0, pay_status="paid", fail_lease=False):
        self.amount, self.pay_status, self.fail_lease = amount, pay_status, fail_lease
        self.fetched, self.paid, self.closed = [], [], False

    async def fetch(self, no, lang):
        if self.fail_lease:
            raise DeviceUnavailable("REDROID_HOSTS not set")
        self.fetched.append(no)
        return Bill(provider="MSEDCL", amount=self.amount, due="15-12-2026") if no.startswith("12") else None

    async def pay(self, otp, lang):
        self.paid.append(otp)
        return ("REF482913", "paid") if self.pay_status == "paid" else (None, self.pay_status)

    async def close(self):
        self.closed = True


def make(bills=None, sid="d1"):
    runtime.reset(sid)
    io = FakeIO()
    d = Dialog(Session(id=sid, channel="call"), io, bills or FakeBills(), caller="+919800000000")
    return d, io


async def say(d, text):
    await d.on_utterance(text)
    if d.task:
        await d.task


def test_full_bill_payment_flow_sends_receipt():
    async def go():
        sms_mod._mock.outbox.clear()
        d, io = make()
        await d.start()
        assert d.s.state == "ASK_TASK" and "Namaste" in io.said[0]
        await say(d, "mujhe bijli ka bill bharna hai")
        assert d.s.state == "ASK_CONSUMER_NO"
        await say(d, "ek do teen chaar paanch chhah saat aath nau")
        assert d.s.state == "CONFIRM_NUMBER" and "1 2 3, 4 5 6, 7 8 9" in io.said[-1]
        await say(d, "haan")
        assert d.s.state == "CONFIRM_PAYMENT"
        assert any("MSEDCL" in x for x in io.said) and "ek hazaar do sau chalees" in io.said[-1]
        await say(d, "haan ji")
        assert d.s.state == "ASK_OTP"
        await say(d, "four five six seven eight nine")
        assert d.bills.paid == ["456789"] and d.s.payment_attempted
        assert d.ended and d.bills.closed
        assert any("REF482913" in m["text"] or "Ref: REF482913" in m["text"] for m in sms_mod._mock.outbox)
        return io

    io = asyncio.run(go())
    assert io.hung  # polite goodbye


def test_no_at_consent_never_pays():
    async def go():
        d, io = make(sid="d2")
        await d.start()
        await say(d, "bijli bill bharna hai consumer number 123456789")
        assert d.s.state == "CONFIRM_NUMBER"
        await say(d, "haan")
        await say(d, "nahi")
        return d, io

    d, io = asyncio.run(go())
    assert d.bills.paid == [] and d.ended and "nahi kiya" in io.hung


def test_wrong_number_is_collected_in_chunks():
    async def go():
        d, io = make(sid="d3")
        await d.start()
        await say(d, "bill bharna hai")
        await say(d, "987654321")
        await say(d, "nahi")
        assert d.s.state == "ASK_NUMBER_CHUNK"
        await say(d, "ek do teen")
        await say(d, "chaar paanch chhah")
        await say(d, "saat aath nau ho gaya")
        assert d.s.state == "CONFIRM_NUMBER" and d.digits == "123456789"
        return d

    asyncio.run(go())


def test_low_confidence_asks_again_then_yes_no_mode():
    async def go():
        d, io = make(sid="d4")
        await d.start()
        await say(d, "kuch samajh nahi")   # unknown -> clarify (one question, two options)
        assert "ya kuch aur" in io.said[-1]
        await say(d, "aaa")                # second miss -> yes/no only
        assert d.s.yes_no_mode and "haan ya nahi" in io.said[-1]
        await say(d, "haan")
        assert d.s.state == "ASK_CONSUMER_NO"
        await d.on_utterance("", confidence=0.1)   # garbled audio: never act on a guess
        await d.task
        assert d.s.state == "ASK_CONSUMER_NO" and d.bills.fetched == []

    asyncio.run(go())


def test_above_limit_waits_for_family_approval(monkeypatch):
    monkeypatch.setattr(get_settings(), "payment_approval_limit", 1000)

    async def go():
        d, io = make(FakeBills(amount=2400), sid="d5")
        await d.start()
        await say(d, "bill bharna hai 123456789")
        await say(d, "haan")
        await d.on_utterance("haan")
        await asyncio.sleep(0.05)
        assert d.s.state == "WAIT_APPROVAL" and d.bills.paid == []
        assert runtime.resolve_approval("d5", True)
        await d.task
        assert d.s.state == "ASK_OTP"

    asyncio.run(go())


def test_family_reject_means_no_payment(monkeypatch):
    monkeypatch.setattr(get_settings(), "payment_approval_limit", 1000)

    async def go():
        d, io = make(FakeBills(amount=2400), sid="d6")
        await d.start()
        await say(d, "bill bharna hai 123456789")
        await say(d, "haan")
        await d.on_utterance("haan")
        await asyncio.sleep(0.05)
        runtime.resolve_approval("d6", False)
        await d.task
        return d, io

    d, io = asyncio.run(go())
    assert d.ended and d.bills.paid == [] and "manzoori nahi" in io.hung


def test_ruko_stops_and_returns_to_start():
    async def go():
        d, io = make(sid="d7")
        await d.start()
        await say(d, "bill bharna hai")
        await d.on_utterance("ruko")
        return d, io

    d, io = asyncio.run(go())
    assert d.s.state == "ASK_TASK" and any("rok diya" in x for x in io.said)


def test_silence_hangup_sends_callback_sms():
    async def go():
        sms_mod._mock.outbox.clear()
        d, io = make(sid="d8")
        await d.start()
        await d.on_silence_reprompt()
        assert "Kya aap wahan hain" in io.said[-1]
        await d.on_silence_hangup()
        return d, io

    d, io = asyncio.run(go())
    assert d.ended and io.hung and sms_mod._mock.outbox[-1]["to"] == "+919800000000"


def test_device_unavailable_ends_call_politely():
    async def go():
        d, io = make(FakeBills(fail_lease=True), sid="d9")
        await d.start()
        await say(d, "bill bharna hai 123456789")
        await say(d, "haan")
        return d, io

    d, io = asyncio.run(go())
    assert d.ended and "uplabdh nahi" in io.hung


def test_scripted_bill_service_binds_and_releases():
    released = []

    async def lease(sid):
        return FakeDriver("rd-1")

    async def release(sid):
        released.append(sid)

    async def speak(t):
        pass

    async def go():
        svc = ScriptedBillService("sb1", speak, lease, release)
        dev = await svc._device()
        assert svc.channel == "rd-1"
        from server.core.control import control
        assert "sb1" in control.sessions("rd-1")
        await svc.close()
        assert "sb1" not in control.sessions("rd-1")

    asyncio.run(go())
    assert released == ["sb1"]
