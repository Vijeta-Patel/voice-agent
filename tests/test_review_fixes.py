"""Regressions for the pre-test review (29 Nov)."""
import pytest

from server.agent.nlu.numbers import normalize_spoken_number
from server.agent.nlu.rules import classify_yes_no, is_stop_command
from server.core.models import Screen
from server.core.models import UIElement as E
from server.core.safety import PaymentBlocked, forbid_secret_entry, is_payment_action


@pytest.mark.parametrize("label", ["Place your order", "Payment", "Proceed to Payment", "Send money", "Recharge now",
                                   "Checkout", "Order now", "भरें", "पे करें"])
def test_payment_labels(label):
    assert is_payment_action(Screen(), E(id="x", text=label))


@pytest.mark.parametrize("label", ["Send", "Subscribe", "Add to cart", "Search", "Enter PIN code"])
def test_not_payment(label):
    assert not is_payment_action(Screen(), E(id="x", text=label))


def test_payment_label_on_child_and_unknown_point():
    box = E(id="b", clickable=True, bounds=(0, 0, 500, 100))
    s = Screen(elements=[box, E(id="l", text="Pay ₹500", bounds=(10, 10, 400, 90))])
    assert is_payment_action(s, box)
    assert is_payment_action(s, None)  # coordinate tap on no known element while Pay is on screen
    assert not is_payment_action(Screen(elements=[E(id="a", text="Chats")]), None)


def test_pin_checks():
    forbid_secret_entry(E(id="p", text="PIN code", editable=True))  # address field: allowed
    with pytest.raises(PaymentBlocked):
        forbid_secret_entry(E(id="p", resource_id="com.x:id/upi_pin", editable=True))
    with pytest.raises(PaymentBlocked):  # no target: any secret box on screen blocks typing
        forbid_secret_entry(None, Screen(elements=[E(id="s", text="", editable=True, password=True)]))


@pytest.mark.parametrize("text,digits", [
    ("so my number is 123456", "123456"), ("mera bill bhar do 123456", "123456"),
    ("बारह चौंतीस छप्पन", "123456"), ("ek do teen chaar", "1234"), ("one two oh four", "1204"),
])
def test_numbers_from_real_stt(text, digits):
    assert normalize_spoken_number(text) == digits


def test_stop_and_yes_no_in_context():
    assert not is_stop_command("bas itna hi", expecting_digits=True)
    assert not is_stop_command("ek minute ruko", expecting_digits=True)
    assert is_stop_command("ruko", expecting_digits=True) and is_stop_command("ek minute ruko")
    assert classify_yes_no("nahi ji") == "no" and classify_yes_no("haan ji") == "yes"


def test_long_sentence_with_stop_is_a_task_not_a_stop():
    assert not is_stop_command("open the cart, go to checkout and stop before paying")
    assert is_stop_command("stop") and is_stop_command("please stop it now")
