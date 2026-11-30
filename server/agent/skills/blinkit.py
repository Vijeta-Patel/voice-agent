"""skills.blinkit_order: open Blinkit, search each item, add the top result, open the cart.
Stops BEFORE payment: the caller reads the cart, gets a spoken yes, then runs pay_steps through the gate.
Blinkit labels change between versions; queries list several spellings. Verify on the real phone."""
from server.agent.cart import HI_NAMES, Cart
from server.agent.nlu.intent import extract_items
from server.agent.skills.base import Step
from server.agent.skills.common import (
    has_label,
    has_text,
    open_step,
    parse_amounts,
    tap_step,
    type_step,
)
from server.core.models import Item, Screen

PKG = "com.grofers.customerapp"
SEARCH = ("Search", "Search for", 'Search "', "search")
ADD = ("ADD", "Add")
CART = ("View cart", "View Cart", "Cart", "Go to cart")


def _english(name: str) -> str:
    """adb can only type ASCII: map "दूध"/"doodh" (e.g. from the LLM) to the English search word."""
    found = extract_items(name)
    return found[0].name if found else name


def blinkit_order_steps(items: list[Item], lang: str) -> list[Step]:
    steps = [open_step("Blinkit", PKG, lang)]
    items = [Item(name=_english(it.name), qty=it.qty) for it in items]
    for it in items:
        spoken = HI_NAMES.get(it.name, it.name) if lang == "hi" else it.name
        steps += [
            tap_step("search", SEARCH, lambda s: any(e.editable for e in s.elements), lang),
            type_step(spoken, "Search", it.name, has_label(*ADD), lang, submit=True),
            tap_step(f"{spoken} add", ADD, has_label(*CART, "+", "−", "-"), lang),
        ]
        for _ in range(max(0, it.qty - 1)):  # stepper "+" for extra units
            steps.append(tap_step(f"ek aur {spoken}" if lang == "hi" else f"one more {it.name}",
                                  ("+", "Increase", "increment"), lambda s: True, lang))
    steps.append(tap_step("cart", CART, has_text("Bill", "To pay", "Grand total", "Proceed"), lang))
    return steps


def cart_from_screen(screen: Screen, items: list[Item]) -> Cart:
    """Cart for read-back. Total = largest ₹ amount near 'To pay'/'Grand total' (best effort)."""
    cart = Cart(items)
    amounts = parse_amounts(screen.visible_text())
    cart.known_total = max(amounts) if amounts else None
    return cart


def pay_steps(lang: str) -> list[Step]:
    """Run only after require_spoken_consent + guard_single_payment. Stops at the UPI PIN screen."""
    return [
        tap_step("order", ("Proceed to pay", "Place order", "Pay", "Proceed"),
                 has_text("UPI", "PIN", "Pay", "payment"), lang),
    ]


