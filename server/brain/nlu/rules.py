"""Rule-based yes/no and stop detection. Always available (no key needed)."""
import re
import unicodedata
from typing import Literal

YesNo = Literal["yes", "no", "unclear"]

_YES = {
    # en / hinglish
    "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "haan", "haa", "han", "ha", "haanji", "ji", "jee",
    "theek", "thik", "sahi", "bilkul", "correct", "right", "kar do", "kardo", "theek hai", "thik hai",
    # marathi
    "ho", "hoy", "hoyy", "chalel",
    # native scripts
    "हाँ", "हां", "हा", "जी", "ठीक", "ठीक है", "बिल्कुल", "होय", "हो",
    "ஆம்", "ஆமா", "சரி", "అవును", "సరే", "ಹೌದು", "ಸರಿ", "হ্যাঁ", "হাঁ", "ঠিক",
}
_NO = {
    "no", "nope", "nah", "nahi", "nahin", "na", "mat", "galat", "wrong", "dont", "don't", "not",
    "nako", "naahi", "nai",
    "नहीं", "नही", "ना", "मत", "गलत", "नको", "नाही",
    "இல்லை", "வேண்டாம்", "కాదు", "వద్దు", "ಇಲ್ಲ", "ಬೇಡ", "না", "নয়",
}
_STOP = {
    "stop", "cancel", "ruko", "rukiye", "ruk jao", "band karo", "band kar do", "bas", "bas karo", "rehne do",
    "abort", "thamba", "thamb",
    "रुको", "रुकिए", "रुक जाओ", "बंद करो", "बस", "बस करो", "रहने दो", "थांबा", "थांब", "रद्द करो",
    "நிறுத்து", "நிறுத்துங்கள்", "ఆపు", "ఆపండి", "ನಿಲ್ಲಿಸು", "ನಿಲ್ಲಿಸಿ", "থামো", "থামুন", "বন্ধ করো",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").casefold()
    # Strip punctuation explicitly; `\w` would also strip Indic vowel signs (e.g. the ा in हाँ).
    text = re.sub(r"[.,!?;:\"()\[\]{}\-–—|/।॥]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _contains(text: str, phrases: set[str]) -> bool:
    padded = f" {text} "
    return any(f" {_norm(p)} " in padded for p in phrases)


# While the caller is reading out digits, "bas" / "bas itna hi" means "that's all", and "ek minute ruko"
# means "wait, let me find it". Only an utterance that is nothing but a clear stop phrase stops then.
_DONE_NOT_STOP = {"bas", "bas itna", "bas itna hi", "bas itne", "बस", "बस इतना", "बस इतना ही"}


def is_stop_command(text: str, expecting_digits: bool = False) -> bool:
    t = _norm(text)
    # A stop is a short utterance ("ruko", "stop", "cancel it", "bas karo ab"). A long request that merely
    # contains the word ("... and stop before paying") is a task, not a Stop.
    if len(t.split()) > 4:
        return False
    if not expecting_digits:
        return _contains(t, _STOP)
    if t in {_norm(p) for p in _DONE_NOT_STOP}:
        return False
    return t in {_norm(p) for p in _STOP}


def is_done_phrase(text: str) -> bool:
    """"bas" / "bas itna hi" / "ho gaya" said after digits: the number is complete."""
    t = _norm(text)
    return t in {_norm(p) for p in _DONE_NOT_STOP} or t in ("ho gaya", "ho gya", "हो गया", "that's all", "done")


def classify_yes_no(text: str, lang: str = "hi") -> YesNo:
    t = _norm(text)
    if not t:
        return "unclear"
    no = _contains(t, _NO)
    # "ji"/"jee" is politeness, not agreement: "nahi ji" is a no.
    yes = _contains(t, _YES - {"ji", "jee", "जी"}) or (_contains(t, {"ji", "jee", "जी"}) and not no)
    # "theek nahi" / "haan nahi" = mixed signal -> never act on it
    if yes and not no:
        return "yes"
    if no and not yes:
        return "no"
    return "unclear"
