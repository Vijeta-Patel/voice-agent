"""Intent + slot extraction. RuleNLU always works (no key). NLU.parse is the entry point Dialog calls.

Intents: pay_bill, order_groceries, find_app, open_app, device_task, help, stop, unknown.
Slots:   provider, consumer_no, items[{name, qty}], app, otp.
"""
import re
import unicodedata

from server.agent.nlu.lang import detect_language
from server.agent.nlu.numbers import normalize_spoken_number
from server.agent.nlu.rules import is_stop_command
from server.agent.prompts import t
from server.core.models import Item, NLUResult, Slots

# ---------- vocab ----------
# canonical app name -> spoken forms (romanised + native script)
APPS: dict[str, tuple[str, ...]] = {
    "WhatsApp": ("whatsapp", "whats app", "watsapp", "vatsap", "वॉट्सऐप", "व्हाट्सएप", "व्हाट्सऐप"),
    "YouTube": ("youtube", "you tube", "यूट्यूब"),
    "Blinkit": ("blinkit", "blink it", "ब्लिंकिट"),
    "Google Pay": ("google pay", "gpay", "g pay", "गूगल पे"),
    "PhonePe": ("phonepe", "phone pe", "फोनपे", "फ़ोनपे"),
    "Paytm": ("paytm", "pay tm", "पेटीएम"),
    "Camera": ("camera", "कैमरा"),
    "Gallery": ("gallery", "photos", "गैलरी"),
    "Settings": ("settings", "setting", "सेटिंग", "सेटिंग्स"),
    "Phone": ("dialer", "phone app"),
    "Messages": ("messages", "sms app", "मैसेज"),
    "Chrome": ("chrome", "browser", "क्रोम"),
    "Google Maps": ("maps", "google maps", "map", "मैप"),
    "Facebook": ("facebook", "फेसबुक"),
    "Instagram": ("instagram", "insta", "इंस्टाग्राम"),
    "Zomato": ("zomato", "ज़ोमैटो", "जोमैटो"),
    "Swiggy": ("swiggy", "स्विगी"),
    "Amazon": ("amazon", "अमेज़न", "अमेजन"),
    "Flipkart": ("flipkart", "फ्लिपकार्ट"),
}

PROVIDERS: dict[str, tuple[str, ...]] = {
    "MSEDCL": ("msedcl", "mahavitaran", "mahadiscom", "महावितरण"),
    "BESCOM": ("bescom",),
    "Tata Power": ("tata power",),
    "Adani Electricity": ("adani",),
    "BSES": ("bses",),
    "TPDDL": ("tpddl",),
    "UPPCL": ("uppcl",),
    "TNEB": ("tneb", "tangedco"),
    "WBSEDCL": ("wbsedcl",),
}

# canonical grocery item -> spoken forms
GROCERIES: dict[str, tuple[str, ...]] = {
    "milk": ("milk", "doodh", "dudh", "दूध"),
    "bread": ("bread", "bred", "double roti", "pav", "ब्रेड"),
    "eggs": ("eggs", "egg", "ande", "anda", "अंडे", "अंडा"),
    "atta": ("atta", "aata", "flour", "आटा"),
    "rice": ("rice", "chawal", "चावल"),
    "dal": ("dal", "daal", "दाल"),
    "sugar": ("sugar", "cheeni", "chini", "shakkar", "चीनी"),
    "tea": ("tea", "chai patti", "chai", "चाय"),
    "salt": ("salt", "namak", "नमक"),
    "oil": ("oil", "tel", "तेल"),
    "butter": ("butter", "makhan", "मक्खन"),
    "curd": ("curd", "dahi", "दही"),
    "paneer": ("paneer", "पनीर"),
    "potato": ("potato", "potatoes", "aloo", "alu", "आलू"),
    "onion": ("onion", "onions", "pyaz", "pyaaz", "kanda", "प्याज"),
    "tomato": ("tomato", "tomatoes", "tamatar", "टमाटर"),
    "banana": ("banana", "bananas", "kela", "kele", "केला", "केले"),
    "biscuits": ("biscuit", "biscuits", "बिस्कुट"),
    "soap": ("soap", "sabun", "साबुन"),
}

_BILL = ("bill", "bijli", "electricity", "light bill", "बिल", "बिजली", "वीज", "light ka")
_ORDER = ("mangao", "mangwa", "mangva", "order", "kharid", "khareed", "buy", "chahiye", "lao", "le aao",
          "मंगाओ", "मँगाओ", "मंगवा", "ऑर्डर", "खरीद", "चाहिए")
_FIND = ("nahi mil raha", "nahin mil raha", "nahi mil rahi", "mil nahi raha", "kahan hai", "kaha hai", "kidhar hai",
         "where is", "can't find", "cannot find", "cant find", "find", "dhundo", "dhoondo", "dikhao",
         "नहीं मिल रहा", "नहीं मिल रही", "कहाँ है", "कहां है", "ढूंढो", "ढूँढो")
_OPEN = ("kholo", "khol do", "khol", "open", "chalao", "chala do", "start", "launch", "खोलो", "खोल दो", "चलाओ")
_HELP = ("help", "madad", "sahayata", "kya kar sakte", "what can you do", "मदद", "सहायता")
# Words that mean "do more than open": the planner handles these.
_TASK = ("search", "dhundh", "message", "msg", "bhejo", "send", "call karo", "call", "photo", "video",
         "play", "chalao gaana", "likho", "type", "set", "alarm", "volume", "wifi", "bluetooth",
         "सर्च", "भेजो", "लिखो", "कॉल")
_AND = (" aur ", " and ", " then ", " phir ", " fir ", " और ", " फिर ")

_QTY_WORDS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhah": 6, "saat": 7,
    "aath": 8, "nau": 9, "das": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "a": 1, "an": 1,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
}
_UNIT_WORDS = {"packet", "packets", "pack", "kilo", "kg", "litre", "liter", "dozen", "darjan", "bottle", "piece",
               "pieces", "पैकेट", "किलो", "लीटर", "दर्जन"}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").casefold()
    text = re.sub(r"[.,!?;:\"()\[\]{}\-–—|/।॥]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _has(text: str, phrases) -> bool:
    padded = f" {text} "
    return any(f" {p} " in padded for p in phrases)


def _find_canon(text: str, table: dict[str, tuple[str, ...]]) -> str | None:
    padded = f" {text} "
    best: tuple[int, str] | None = None  # earliest match wins
    for canon, forms in table.items():
        for f in forms:
            i = padded.find(f" {f} ")
            if i >= 0 and (best is None or i < best[0]):
                best = (i, canon)
    return best[1] if best else None


def extract_items(text: str) -> list[Item]:
    """'do doodh aur ek bread' -> [milk x2, bread x1]. Quantity = number just before the item (units skipped)."""
    toks = _norm(text).split()
    items: dict[str, int] = {}
    i = 0
    while i < len(toks):
        matched = None
        for canon, forms in GROCERIES.items():
            for f in sorted(forms, key=lambda f: -len(f.split())):
                n = len(f.split())
                if toks[i:i + n] == f.split():
                    matched = (canon, n)
                    break
            if matched:
                break
        if not matched:
            i += 1
            continue
        canon, n = matched
        qty = 1
        j = i - 1
        while j >= 0 and toks[j] in _UNIT_WORDS:
            j -= 1
        if j >= 0:
            if toks[j].isdigit():
                qty = int(toks[j])
            elif toks[j] in _QTY_WORDS:
                qty = _QTY_WORDS[toks[j]]
        items[canon] = items.get(canon, 0) + qty if canon in items else qty
        i += n
    return [Item(name=k, qty=v) for k, v in items.items()]


def _app_after_open(text: str) -> str | None:
    """Unknown app names: 'open xyz' / 'xyz kholo' -> 'xyz'."""
    m = re.search(r"\bopen ([\w ]{2,30}?)(?: app)?$", text)
    if m:
        return m.group(1).strip()
    m = re.search(r"^(?:mera |meri |my )?([\w ]{2,30}?)(?: app)? (?:kholo|khol do|chalao|खोलो)$", text)
    if m:
        return m.group(1).strip()
    return None


class RuleNLU:
    """Keyword rules. Confidence: 0.9 clear, 0.6 guessed, 0.0 unknown."""

    def parse(self, text: str, lang: str | None = None, state: str | None = None) -> NLUResult:
        raw = text or ""
        lang = lang or detect_language(raw)
        n = _norm(raw)
        slots = Slots()
        if not n:
            return NLUResult(intent="unknown", confidence=0.0, lang=lang)
        if is_stop_command(raw):
            return NLUResult(intent="stop", confidence=0.95, lang=lang)

        # Dialog is waiting for digits: don't reinterpret them as a new intent.
        if state in ("ASK_CONSUMER_NO", "ASK_NUMBER_CHUNK", "ASK_OTP"):
            digits = normalize_spoken_number(raw, lang)
            if state == "ASK_OTP":
                slots.otp = digits or None
            else:
                slots.consumer_no = digits or None
            return NLUResult(intent="pay_bill", slots=slots, confidence=0.9 if digits else 0.0, lang=lang)

        app = _find_canon(n, APPS)
        items = extract_items(n)
        provider = _find_canon(n, PROVIDERS)

        if _has(n, _BILL) or provider:
            slots.provider = provider
            digits = normalize_spoken_number(raw, lang)
            if len(digits) >= 6:
                slots.consumer_no = digits
            return NLUResult(intent="pay_bill", slots=slots, confidence=0.9, lang=lang)

        if items and (_has(n, _ORDER) or app in (None, "Blinkit")):
            slots.items, slots.app = items, app or "Blinkit"
            return NLUResult(intent="order_groceries", slots=slots, confidence=0.9 if _has(n, _ORDER) else 0.6, lang=lang)

        if _has(n, _ORDER) and not app and not _has(n, _TASK) and not _has(n, _HELP):
            # "order something for me" / "kuch mangao": an order with no items yet -> ask what to order
            return NLUResult(intent="order_groceries", slots=slots, confidence=0.8, lang=lang)

        if _has(n, _FIND) and app:
            slots.app = app
            return NLUResult(intent="find_app", slots=slots, confidence=0.9, lang=lang)

        is_open = _has(n, _OPEN)
        more = _has(n, _TASK) or any(a in f" {n} " for a in _AND)
        if app and is_open and not more:
            slots.app = app
            return NLUResult(intent="open_app", slots=slots, confidence=0.9, lang=lang)
        if app and more:
            slots.app = app
            return NLUResult(intent="device_task", slots=slots, confidence=0.8, lang=lang)
        if is_open and (name := _app_after_open(n)):
            slots.app = name
            return NLUResult(intent="open_app", slots=slots, confidence=0.6, lang=lang)
        if app:  # only an app name was said
            slots.app = app
            return NLUResult(intent="open_app", slots=slots, confidence=0.6, lang=lang)
        if _has(n, _HELP):
            return NLUResult(intent="help", confidence=0.9, lang=lang)
        if _has(n, _TASK) or is_open:
            return NLUResult(intent="device_task", confidence=0.5, lang=lang)
        return NLUResult(intent="unknown", confidence=0.0, lang=lang)


class NLU:
    """Entry point. LLMNLU (optional) plugs in here later; any LLM error falls back to rules."""

    def __init__(self, llm=None) -> None:
        self.rules = RuleNLU()
        self.llm = llm

    async def parse(self, text: str, lang: str | None = None, state: str | None = None) -> NLUResult:
        result = self.rules.parse(text, lang, state)
        if self.llm is None or result.intent == "stop" or result.confidence >= 0.9:
            return result
        try:
            llm_result = await self.llm.parse(text, result.lang, state)
        except Exception:  # noqa: BLE001 - the LLM must never break the conversation
            return result
        return llm_result if llm_result.confidence > result.confidence else result


def _make_nlu() -> NLU:
    from server.agent.nlu.llm import make_llm_nlu
    return NLU(make_llm_nlu())


nlu = _make_nlu()

_OPTION_LABELS = {
    "pay_bill": {"hi": "bijli ka bill bharna", "en": "to pay the electricity bill"},
    "order_groceries": {"hi": "saman mangana", "en": "to order groceries"},
    "find_app": {"hi": "koi app dhoondhna", "en": "to find an app"},
    "open_app": {"hi": "koi app kholna", "en": "to open an app"},
    "device_task": {"hi": "phone par koi kaam karna", "en": "to do something on the phone"},
    "help": {"hi": "madad", "en": "help"},
}


def clarify(options: list[str], lang: str = "hi") -> str:
    """One question, two options. Options may be intent names or plain phrases."""
    if len(options) < 2:
        raise ValueError("clarify needs two options")

    def label(o: str) -> str:
        table = _OPTION_LABELS.get(o)
        return (table.get(lang) or table["en"]) if table else o

    return t("clarify_two", lang, a=label(options[0]), b=label(options[1]))
