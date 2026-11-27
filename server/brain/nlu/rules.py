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


def is_stop_command(text: str) -> bool:
    return _contains(_norm(text), _STOP)


def classify_yes_no(text: str, lang: str = "hi") -> YesNo:
    t = _norm(text)
    if not t:
        return "unclear"
    yes, no = _contains(t, _YES), _contains(t, _NO)
    # "theek nahi" / "haan nahi" = mixed signal -> never act on it
    if yes and not no:
        return "yes"
    if no and not yes:
        return "no"
    return "unclear"
