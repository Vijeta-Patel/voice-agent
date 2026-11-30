"""Skills run against a scripted FakeDriver with a tiny local runner (teammate's run_steps is not built yet)."""
import asyncio

from server.agent.skills import blinkit
from server.agent.skills import electricity_bill as eb
from server.agent.skills.find_app import find_app_steps
from server.core.models import Item, Screen, UIElement
from server.devices.base import FakeDriver


def scr(pkg, *texts, editable=()):
    return Screen(package=pkg, elements=[
        UIElement(id=f"n{i}", text=x, clickable=True, editable=x in editable, bounds=(0, i * 100, 500, i * 100 + 90))
        for i, x in enumerate(texts)])


class ScriptedDriver(FakeDriver):
    """Each mutating call advances to the next screen in `screens`."""
    def __init__(self, screens):
        super().__init__("sd", screens[0])
        self.screens, self.i = screens, 0

    async def _advance(self):
        self.i = min(self.i + 1, len(self.screens) - 1)
        self.screen = self.screens[self.i]

    async def open_app(self, n):
        await super().open_app(n); await self._advance()

    async def open_url(self, u):
        self.calls.append(("open_url", u)); await self._advance()

    async def type(self, text, target=None):
        await super().type(text, target); await self._advance()

    async def tap(self, target):
        await super().tap(target)
        if not str(target).startswith("n") or self.screen.get(target) and not self.screen.get(target).editable:
            await self._advance()


async def run(steps, dev, check=True):
    said = []
    for st in steps:
        said.append(st.say)
        await st.action(dev)
        assert not check or st.expect(await dev.get_screen()), f"step failed: {st.label}"
    return said


def test_electricity_bill_fetch_and_pay():
    p = "com.android.browser"
    dev = ScriptedDriver([
        scr("launcher", "Home"),
        scr(p, "Consumer number", "", "Fetch bill", editable=("",)),
        scr(p, "Consumer number", "12345678", "Fetch bill", editable=("12345678",)),
        scr(p, "Provider: Demo Electricity Board", "Amount: ₹1,240", "Due date: 5 December 2026", "Pay now"),
        scr(p, "Enter OTP", "", "Confirm payment", editable=("",)),
        scr(p, "Enter OTP", "123456", "Confirm payment", editable=("123456",)),
        scr(p, "Payment successful", "Reference ID: DEMO00012345"),
    ])
    said = asyncio.run(run(eb.fetch_steps("12345678", "hi", url="http://x/demo/bill"), dev))
    assert "1 2 3, 4 5 6, 7 8" in said[1]
    bill = eb.read_bill(dev.screen)
    assert bill.amount == 1240 and bill.due == "5 December 2026" and bill.provider == "Demo Electricity Board"
    asyncio.run(run(eb.pay_steps("123456", "hi"), dev))
    assert eb.read_receipt(dev.screen) == "DEMO00012345"


def test_blinkit_steps_shape():
    steps = blinkit.blinkit_order_steps([Item(name="milk", qty=2), Item(name="bread")], "hi")
    labels = [s.label for s in steps]
    assert labels[0] == "open_app Blinkit" and labels[-1] == "tap View cart"
    assert sum(l.startswith("tap +") for l in labels) == 1  # one extra milk
    assert "doodh" in steps[2].say


def test_blinkit_cart_total_from_screen():
    cart = blinkit.cart_from_screen(scr("x", "Milk ₹30", "To pay", "₹105"), [Item(name="milk")])
    assert cart.total == 105


def test_find_app_highlights_icon():
    dev = FakeDriver()
    asyncio.run(run(find_app_steps("WhatsApp", "com.whatsapp", "hi", "ch"), dev, check=False))
    assert ("highlight", (40, 200, 260, 420)) in dev.calls and ("open_app", "com.whatsapp") in dev.calls
