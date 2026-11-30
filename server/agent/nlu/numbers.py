"""Spoken numbers -> digits, and digits -> speech. Used for consumer numbers, OTPs, quantities, amounts.

normalize_spoken_number rules:
- Digits already in the text are kept ("mera number 123 456" -> "123456").
- Devanagari/Bengali/Tamil/... digits become ASCII digits.
- "double five" -> "55", "triple zero" -> "000" (also do baar / teen baar is not handled; say "double").
- Without a multiplier word, number words are read digit by digit: "teen char saat" -> "347".
  English "twenty five" -> "25" (tens + unit are joined).
- With a multiplier (sau/hundred/hazaar/thousand/lakh), the run is read as one cardinal: "ek sau bees" -> "120".
"""
import re
import unicodedata

# ---------- word tables ----------
_EN_UNITS = {
    "zero": 0, "oh": 0, "o": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}

# Hindi 0-99 (romanised, as STT and users commonly spell them).
_HI_0_99 = (
    "shunya ek do teen char paanch chhah saat aath nau das gyarah barah terah chaudah pandrah solah satrah "
    "atharah unnees bees ikkees baees teyees chaubees pachchees chhabbees sattaees atthaees untees tees "
    "ikattees battees taintees chauntees paintees chhattees saintees adtees untalees chalees iktalees "
    "bayalees taintalees chavalees paintalees chhiyalees saintalees adtalees unchaas pachaas ikyavan "
    "baavan tirpan chauvan pachpan chhappan sattavan atthavan unsath saath iksath basath tirsath chausath "
    "painsath chhiyasath sadsath adsath unhattar sattar ikhattar bahattar tihattar chauhattar pachhattar "
    "chhihattar sathattar athhattar unaasi assi ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi "
    "sataasi athaasi navaasi nabbe ikyaanve baanve tiraanve chauraanve pachaanve chhiyaanve sattaanve "
    "atthaanve ninyaanve"
).split()
_HI = {w: i for i, w in enumerate(_HI_0_99)}
_HI.update({
    # common spelling variants
    "sunya": 0, "shoonya": 0, "chaar": 4, "panch": 5, "paach": 5, "chhe": 6, "che": 6, "chhah": 6, "chah": 6,
    "sat": 7, "aat": 8, "ath": 8, "dus": 10, "bis": 20, "pachis": 25, "pacchis": 25, "tis": 30, "chalis": 40,
    "pachas": 50, "sath": 60, "assee": 80, "nabbey": 90,
})
# Marathi (romanised) basics.
_MR = {"don": 2, "pach": 5, "saha": 6, "daha": 10, "vees": 20, "tees": 30, "chalis": 40, "pannas": 50}
# Native-script words.
_NATIVE = {
    # Hindi
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15, "पन्द्रह": 15, "सोलह": 16, "सत्रह": 17,
    "अठारह": 18, "उन्नीस": 19, "बीस": 20, "इक्कीस": 21, "बाईस": 22, "तेईस": 23, "चौबीस": 24, "पच्चीस": 25,
    "छब्बीस": 26, "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30, "पैंतीस": 35, "चौंतीस": 34,
    "चालीस": 40, "पैंतालीस": 45, "पचास": 50, "पचपन": 55, "छप्पन": 56, "साठ": 60, "पैंसठ": 65,
    "सत्तर": 70, "पचहत्तर": 75, "अस्सी": 80, "पचासी": 85, "नब्बे": 90, "पंचानवे": 95, "निन्यानवे": 99,
    # Marathi
    "दोन": 2, "पाच": 5, "सहा": 6, "नऊ": 9, "दहा": 10,
}
_MULTIPLIERS = {
    "hundred": 100, "sau": 100, "so": 100, "सौ": 100, "shambhar": 100, "शंभर": 100,
    "thousand": 1000, "hazaar": 1000, "hazar": 1000, "hajar": 1000, "हज़ार": 1000, "हजार": 1000,
    "lakh": 100_000, "lac": 100_000, "laakh": 100_000, "लाख": 100_000,
}
_AMBIGUOUS = {"do", "so", "o", "oh", "na", "ek"}
_REPEAT = {"double": 2, "triple": 3, "dabal": 2, "tripal": 3, "डबल": 2, "ट्रिपल": 3}


def _word_value(w: str) -> int | None:
    for table in (_EN_UNITS, _EN_TENS, _HI, _MR, _NATIVE):
        if w in table:
            return table[w]
    return None


def _to_ascii_digits(text: str) -> str:
    out = []
    for ch in text:
        if ch.isdigit() and not ch.isascii():
            out.append(str(unicodedata.digit(ch)))
        else:
            out.append(ch)
    return "".join(out)


def _tokens(text: str) -> list[str]:
    text = _to_ascii_digits(unicodedata.normalize("NFC", text)).casefold()
    return [t for t in re.split(r"[\s,.\-–/:;]+", text) if t]


def _cardinal(values: list[int]) -> int:
    total = current = 0
    for v in values:
        if v == 100:
            current = (current or 1) * 100
        elif v >= 1000:
            total += (current or 1) * v
            current = 0
        else:
            current += v
    return total + current


def _run_to_digits(run: list[tuple[str, int]]) -> str:
    """A run of consecutive number words -> digit string."""
    if any(kind == "mult" for kind, _ in run):
        return str(_cardinal([v for _, v in run]))
    out: list[str] = []
    i = 0
    while i < len(run):
        kind, v = run[i]
        if kind == "tens" and i + 1 < len(run) and run[i + 1][0] == "unit" and 1 <= run[i + 1][1] <= 9:
            out.append(str(v + run[i + 1][1]))
            i += 2
            continue
        out.append(str(v))
        i += 1
    return "".join(out)


def normalize_spoken_number(text: str, lang: str = "hi") -> str:
    """Return only the digits the user spoke. Empty string if none were found."""
    result: list[str] = []
    run: list[tuple[str, int]] = []
    repeat = 1

    def flush() -> None:
        nonlocal run
        if run:
            result.append(_run_to_digits(run))
            run = []

    toks = _tokens(text)

    def numberish(t: str | None) -> bool:
        # A spoken number word (ambiguous ones too: "ek do teen") or a single digit. A long numeral
        # ("bhar do 123456") does not make "do" a number.
        if not t:
            return False
        if t.isdigit():
            return len(t) == 1
        return t in _REPEAT or t in _MULTIPLIERS or _word_value(t) is not None

    for k, tok in enumerate(toks):
        # "do" (two / "do it"), "so" (hundred / "so"), "o" (zero / "oh"): numbers only beside other numbers.
        if tok in _AMBIGUOUS and not (numberish(toks[k - 1] if k else None)
                                      or numberish(toks[k + 1] if k + 1 < len(toks) else None)):
            flush()
            repeat = 1
            continue
        if tok in _REPEAT:
            flush()
            repeat = _REPEAT[tok]
            continue
        if tok.isdigit():
            flush()
            result.append(tok * repeat if len(tok) == 1 else tok)
            repeat = 1
            continue
        if tok in _MULTIPLIERS:
            run.append(("mult", _MULTIPLIERS[tok]))
            continue
        v = _word_value(tok)
        if v is None:
            flush()  # filler word ("mera", "number", "hai") ends a run
            repeat = 1
            continue
        if repeat > 1:
            flush()
            result.append(str(v) * repeat)
            repeat = 1
            continue
        kind = "tens" if tok in _EN_TENS else "unit"
        run.append((kind, v))
    flush()
    return "".join(result)


def group_digits_for_speech(digits: str, size: int = 3) -> str:
    """'123456789' -> '1 2 3, 4 5 6, 7 8 9' so TTS reads it slowly in groups."""
    d = re.sub(r"\D", "", digits)
    groups = [" ".join(d[i : i + size]) for i in range(0, len(d), size)]
    return ", ".join(groups)


def _en_words(n: int) -> str:
    if n < 20:
        return [k for k, v in _EN_UNITS.items() if v == n and k not in ("oh", "o")][0]
    if n < 100:
        tens = [k for k, v in _EN_TENS.items() if v == n // 10 * 10][0]
        return tens + ("" if n % 10 == 0 else " " + _en_words(n % 10))
    for size, name in ((10_000_000, "crore"), (100_000, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return f"{_en_words(n // size)} {name}" + (f" {_en_words(rest)}" if rest else "")
    return str(n)


def _hi_words(n: int) -> str:
    if n < 100:
        return _HI_0_99[n]
    for size, name in ((10_000_000, "karod"), (100_000, "laakh"), (1000, "hazaar"), (100, "sau")):
        if n >= size:
            rest = n % size
            return f"{_hi_words(n // size)} {name}" + (f" {_hi_words(rest)}" if rest else "")
    return str(n)


def indian_grouping(n: int) -> str:
    """1234567 -> '12,34,567'."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def amount_to_speech(amount: float, lang: str = "hi") -> str:
    """₹1240 -> 'ek hazaar do sau chaalis rupaye' / 'one thousand two hundred forty rupees'.
    Other languages get Indian-grouped digits + ₹; Indic TTS voices read digits natively."""
    rupees = int(round(amount))
    paise = int(round((amount - int(amount)) * 100))
    if lang == "hi":
        s = f"{_hi_words(rupees)} rupaye"
        return s + (f" {_hi_words(paise)} paise" if paise else "")
    if lang == "en":
        s = f"{_en_words(rupees)} rupees"
        return s + (f" and {_en_words(paise)} paise" if paise else "")
    return f"₹{indian_grouping(rupees)}"
