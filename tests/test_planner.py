"""Planner + run_steps on FakeDriver with a scripted fake LLM (no key, no network)."""
import asyncio
import time

from server.agent.llm import ToolCall
from server.agent.planner import Planner, element_at, render_screen
from server.agent.skills.base import Step, run_steps
from server.core.events import bus
from server.core.models import Screen, Session, UIElement
from server.core.runtime import Cancelled, runtime
from server.core.safety import cancel_all
from server.devices.base import DeviceError, FakeDriver


class FakeLLM:
    name = "fake"

    def __init__(self, calls):
        self.calls = list(calls)
        self.prompts = []

    async def choose(self, system, user, tools):
        self.prompts.append(user)
        return self.calls.pop(0) if self.calls else ToolCall("fail", {"reason": "out of script"})


def run(coro):
    return asyncio.run(coro)


def pay_screen(pin=False):
    els = [UIElement(id="n0", text="Total ₹240", cls="TextView", bounds=(0, 0, 500, 90)),
           UIElement(id="n1", text="Place order", cls="android.widget.Button", clickable=True, bounds=(0, 100, 500, 190))]
    if pin:
        els.append(UIElement(id="n2", text="Enter UPI PIN", cls="EditText", editable=True, password=True,
                             bounds=(0, 200, 500, 290)))
    return Screen(package="com.shop", elements=els)


async def _no_sleep(*_a, **_k):
    return None


def fast(monkeypatch):
    import server.agent.planner as p
    monkeypatch.setattr(p, "SETTLE_SEC", 0)


def test_planner_opens_app_and_finishes(monkeypatch):
    fast(monkeypatch)
    said = []

    async def speak(t):
        said.append(t)

    llm = FakeLLM([ToolCall("open_app", {"name": "WhatsApp", "say": "Main WhatsApp khol raha hoon."}),
                   ToolCall("done", {"summary": "WhatsApp khul gaya."})])
    dev = FakeDriver("p1")
    q = bus.subscribe("p1")
    res = run(Planner(llm).run("WhatsApp kholo", dev, "pl-1", speak=speak))
    assert res.ok and res.status == "done" and res.steps == 2
    assert ("open_app", "WhatsApp") in dev.calls
    # The named app is opened directly before planning, then the planner continues and finishes.
    assert said[0] == "Main WhatsApp khol raha hoon." and said[-1] == "WhatsApp khul gaya."
    steps = [q.get_nowait() for _ in range(q.qsize())]
    assert any(e.get("type") == "step" and e["action"] == "open_app WhatsApp" and e["png_b64"] for e in steps)
    assert "n0 TextView \"WhatsApp\"" in llm.prompts[0]


def test_planner_tap_by_element_highlights_and_types(monkeypatch):
    fast(monkeypatch)
    llm = FakeLLM([ToolCall("tap", {"element_id": "n1", "say": "Search dabaa raha hoon"}),
                   ToolCall("type", {"text": "bhajan", "element_id": "n1", "submit": True, "say": "bhajan likh raha hoon"}),
                   ToolCall("done", {"summary": "ok"})])
    dev = FakeDriver("p2")
    q = bus.subscribe("p2")
    res = run(Planner(llm).run("search bhajan", dev, "pl-2"))
    assert res.ok
    assert ("tap", "n1") in dev.calls and ("type", "bhajan", None) in dev.calls and ("enter",) in dev.calls
    evs = [q.get_nowait() for _ in range(q.qsize())]
    assert {"type": "highlight", "bounds": [40, 80, 1040, 160]} in evs
    assert "[screen did NOT change]" in llm.prompts[1]  # FakeDriver screen is static


def test_payment_button_tap_is_blocked_and_no_consent_means_no_payment(monkeypatch):
    fast(monkeypatch)
    llm = FakeLLM([ToolCall("tap", {"element_id": "n1", "say": "order"}),
                   ToolCall("request_payment", {"element_id": "n1", "amount": 240, "payee": "Shop", "say": "pay"})])
    dev = FakeDriver("p3", pay_screen())
    res = run(Planner(llm).run("order karo", dev, "pl-3"))
    assert res.status == "payment_blocked"
    assert not any(c[0] == "tap" for c in dev.calls)
    assert "BLOCKED tap on payment button" in llm.prompts[1]


def test_payment_with_spoken_yes_taps_once(monkeypatch):
    fast(monkeypatch)
    asked = []

    async def consent(amount, payee):
        asked.append((amount, payee))
        return True

    llm = FakeLLM([ToolCall("request_payment", {"element_id": "n1", "amount": 240, "payee": "Shop", "say": "pay"}),
                   ToolCall("request_payment", {"element_id": "n1", "amount": 240, "payee": "Shop", "say": "pay"})])
    dev = FakeDriver("p4", pay_screen())
    s = Session(id="pl-4")
    res = run(Planner(llm).run("order", dev, "pl-4", consent=consent, session=s))
    assert asked == [(240.0, "Shop")]
    assert dev.calls.count(("tap", "n1")) == 1  # second attempt refused by guard_single_payment
    assert res.status == "payment_blocked" and s.payment_attempted


def test_payment_denied_by_user(monkeypatch):
    fast(monkeypatch)

    async def consent(amount, payee):
        return False

    llm = FakeLLM([ToolCall("request_payment", {"element_id": "n1", "amount": 240, "payee": "Shop", "say": "pay"})])
    dev = FakeDriver("p5", pay_screen())
    res = run(Planner(llm).run("order", dev, "pl-5", consent=consent))
    assert res.status == "payment_blocked" and not any(c[0] == "tap" for c in dev.calls)


def test_never_types_into_pin_field(monkeypatch):
    fast(monkeypatch)
    screen = Screen(package="com.bank", elements=[
        UIElement(id="n0", text="Password", cls="EditText", editable=True, password=True, bounds=(0, 0, 9, 9))])
    llm = FakeLLM([ToolCall("type", {"text": "1234", "element_id": "n0", "say": "x"})])
    dev = FakeDriver("p6", screen)
    res = run(Planner(llm).run("login", dev, "pl-6"))
    assert res.status == "secret_field" and not any(c[0] == "type" for c in dev.calls)


def test_pin_screen_stops_before_asking_llm(monkeypatch):
    fast(monkeypatch)
    llm = FakeLLM([])
    dev = FakeDriver("p7", pay_screen(pin=True))
    res = run(Planner(llm).run("pay", dev, "pl-7"))
    assert res.status == "secret_field" and llm.prompts == []


def test_no_llm_reports_key_not_set():
    res = run(Planner(None).run("x", FakeDriver(), "pl-8"))  # no override, no env key
    assert res.status == "no_llm" and "not set" in res.summary


def test_stop_halts_planner_within_1s(monkeypatch):
    class SlowLLM(FakeLLM):
        async def choose(self, system, user, tools):
            await asyncio.sleep(0.05)
            return ToolCall("scroll", {"direction": "down", "say": "scroll"})

    import server.agent.planner as p
    monkeypatch.setattr(p, "SETTLE_SEC", 0.05)

    async def go():
        dev = FakeDriver("p9")
        task = runtime.attach_task("pl-9", asyncio.create_task(Planner(SlowLLM([])).run("x", dev, "pl-9")))
        await asyncio.sleep(0.3)
        n_before = len(dev.calls)
        t0 = time.monotonic()
        await cancel_all("pl-9")
        try:
            await task
        except (asyncio.CancelledError, Cancelled):
            pass
        elapsed = time.monotonic() - t0
        await asyncio.sleep(0.2)
        return elapsed, n_before, len(dev.calls)

    elapsed, before, after = run(go())
    runtime.reset("pl-9")
    assert elapsed < 1.0 and before > 0 and after == before  # no further actions after Stop


def test_render_and_element_at():
    s = pay_screen(pin=True)
    text = render_screen(s)
    assert 'n1 Button "Place order"' in text and "edit,password" in text
    assert element_at(s, 10, 150).id == "n1"
    assert element_at(s, 9999, 9999) is None


def test_run_steps_dismisses_popup_once_then_retries(monkeypatch):
    popup = Screen(package="x", elements=[UIElement(id="u", text="Update available"),
                                          UIElement(id="b", text="Not now", clickable=True)])
    good = Screen(package="com.app", elements=[UIElement(id="ok", text="Home")])

    class D(FakeDriver):
        def __init__(self):
            super().__init__("rs", popup)

        async def tap(self, target):
            await super().tap(target)
            if target == "b":
                self.screen = good

    dev = D()
    steps = [Step(say="open", action=lambda d: d.open_app("x"), expect=lambda s: s.package == "com.app", label="open x")]
    said = []

    async def speak(t):
        said.append(t)

    res = run(run_steps(steps, dev, "rs-1", speak))
    assert res.ok and ("tap", "b") in dev.calls and said == ["open"]
    assert dev.calls.count(("open_app", "x")) == 2


def test_run_steps_fails_and_reports():
    class Broken(FakeDriver):
        async def open_app(self, n):
            raise DeviceError("not installed")

    steps = [Step(say="", action=lambda d: d.open_app("zz"), expect=lambda s: True, label="open zz")]

    async def speak(t):
        pass

    res = run(run_steps(steps, Broken(), "rs-2", speak))
    assert not res.ok and res.failed_step == 0 and "not installed" in res.reason
