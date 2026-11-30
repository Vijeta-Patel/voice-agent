"""Flow 2 cart: read back in the user's language, edit by voice.
"bread hata do" -> remove; "do doodh kar do" -> milk qty 2; "aur ande bhi" / "add eggs" -> add."""
from dataclasses import dataclass, field

from server.agent.nlu.intent import GROCERIES, _norm, extract_items
from server.agent.nlu.numbers import amount_to_speech
from server.agent.prompts import t
from server.core.models import Item

HI_NAMES = {
    "milk": "doodh", "bread": "bread", "eggs": "ande", "atta": "atta", "rice": "chawal", "dal": "dal",
    "sugar": "cheeni", "tea": "chai patti", "salt": "namak", "oil": "tel", "butter": "makhan", "curd": "dahi",
    "paneer": "paneer", "potato": "aloo", "onion": "pyaaz", "tomato": "tamatar", "banana": "kele",
    "biscuits": "biscuit", "soap": "sabun",
}
_REMOVE = ("hata do", "hatao", "hata", "nikal do", "nikalo", "remove", "delete", "mat lo", "nahi chahiye",
           "cancel", "हटा दो", "हटाओ", "निकाल दो", "नहीं चाहिए")
_SET = ("kar do", "kardo", "karo", "make it", "kar dijiye", "chahiye sirf", "only", "कर दो", "करो")
_ADD = ("aur", "bhi", "add", "plus", "also", "और", "भी", "डाल दो", "daal do", "dal do")


@dataclass
class CartLine:
    name: str
    qty: int = 1
    price: float | None = None  # per unit, read from the app screen if known


@dataclass
class EditResult:
    changed: bool
    op: str = ""  # remove | set | add | none
    names: list[str] = field(default_factory=list)


class Cart:
    def __init__(self, items: list[Item] | None = None) -> None:
        self.lines: dict[str, CartLine] = {}
        self.known_total: float | None = None  # read from the app's cart screen; cleared by any edit
        for it in items or []:
            self.add(it.name, it.qty)

    def add(self, name: str, qty: int = 1, price: float | None = None) -> None:
        line = self.lines.get(name)
        if line:
            line.qty += qty
            line.price = price if price is not None else line.price
        else:
            self.lines[name] = CartLine(name, qty, price)

    def set_qty(self, name: str, qty: int) -> None:
        if qty <= 0:
            self.lines.pop(name, None)
        elif name in self.lines:
            self.lines[name].qty = qty
        else:
            self.lines[name] = CartLine(name, qty)

    def remove(self, name: str) -> None:
        self.lines.pop(name, None)

    @property
    def total(self) -> float | None:
        if self.known_total is not None:
            return self.known_total
        if not self.lines or any(l.price is None for l in self.lines.values()):
            return None
        return sum(l.qty * l.price for l in self.lines.values())  # type: ignore[operator]

    def items(self) -> list[Item]:
        return [Item(name=l.name, qty=l.qty) for l in self.lines.values()]

    def _name(self, name: str, lang: str) -> str:
        return HI_NAMES.get(name, name) if lang in ("hi", "mr") else name

    def read_back(self, lang: str = "hi") -> str:
        if not self.lines:
            return "Aapki tokri khaali hai." if lang == "hi" else "Your cart is empty."
        sep = " aur " if lang == "hi" else " and "
        parts = [f"{l.qty} {self._name(l.name, lang)}" for l in self.lines.values()]
        items = ", ".join(parts[:-1]) + sep + parts[-1] if len(parts) > 1 else parts[0]
        total = self.total
        if total is None:
            q = "Kya order karun?" if lang == "hi" else "Shall I place the order?"
            return (f"Aapki tokri mein: {items}. {q}" if lang == "hi" else f"Your cart has: {items}. {q}")
        return t("cart_read", lang, items=items, total=amount_to_speech(total, lang))

    def apply_edit(self, text: str) -> EditResult:
        n = _norm(text)
        padded = f" {n} "
        mentioned = extract_items(n)
        if not mentioned:
            return EditResult(False, "none")
        names = [i.name for i in mentioned]
        self.known_total = None
        has = lambda ws: any(f" {w} " in padded for w in ws)  # noqa: E731
        if has(_REMOVE):
            for nm in names:
                self.remove(nm)
            return EditResult(True, "remove", names)
        if has(_SET) and not has(("aur", "add", "plus", "also", "और")):
            for it in mentioned:
                self.set_qty(it.name, it.qty)
            return EditResult(True, "set", names)
        if has(_ADD) or all(nm not in self.lines for nm in names):
            for it in mentioned:
                self.add(it.name, it.qty)
            return EditResult(True, "add", names)
        for it in mentioned:  # "2 doodh" alone for an item already in the cart -> set
            self.set_qty(it.name, it.qty)
        return EditResult(True, "set", names)


assert set(HI_NAMES) == set(GROCERIES), "every grocery needs a Hindi name"
