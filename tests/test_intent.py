import pytest

from server.agent.nlu.intent import RuleNLU, clarify, extract_items

nlu = RuleNLU()


@pytest.mark.parametrize("text,intent,app", [
    ("Blinkit se doodh aur bread mangao", "order_groceries", "Blinkit"),
    ("WhatsApp nahi mil raha", "find_app", "WhatsApp"),
    ("open WhatsApp", "open_app", "WhatsApp"),
    ("whatsapp kholo", "open_app", "WhatsApp"),
    ("व्हाट्सएप खोलो", "open_app", "WhatsApp"),
    ("open YouTube and search bhajan", "device_task", "YouTube"),
    ("ruko", "stop", None),
    ("mujhe bijli ka bill bharna hai", "pay_bill", None),
    ("madad chahiye", "help", None),
    ("asdf qwerty", "unknown", None),
    ("", "unknown", None),
])
def test_intents(text, intent, app):
    r = nlu.parse(text)
    assert r.intent == intent
    assert r.slots.app == app


def test_bill_slots():
    r = nlu.parse("MSEDCL bill, consumer number ek do teen char paanch chhah saat aath")
    assert r.slots.provider == "MSEDCL"
    assert r.slots.consumer_no == "12345678"


def test_state_expects_digits():
    r = nlu.parse("double five teen", state="ASK_CONSUMER_NO")
    assert r.slots.consumer_no == "553" and r.intent == "pay_bill"
    assert nlu.parse("haan ji", state="ASK_OTP").confidence == 0.0


def test_items_with_qty():
    items = {i.name: i.qty for i in extract_items("do packet doodh aur ek bread aur 6 ande")}
    assert items == {"milk": 2, "bread": 1, "eggs": 6}


def test_clarify():
    assert clarify(["pay_bill", "order_groceries"], "hi") == "Kya aap bijli ka bill bharna chahte hain, ya saman mangana?"
    assert "or" in clarify(["a", "b"], "en")
