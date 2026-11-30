"""Detect the user's language from script + keywords. Code-mixed Hinglish counts as Hindi."""
import re

SUPPORTED = ("hi", "mr", "ta", "te", "kn", "bn", "en")

_SCRIPTS = [
    ("ta", re.compile(r"[஀-௿]")),
    ("te", re.compile(r"[ఀ-౿]")),
    ("kn", re.compile(r"[ಀ-೿]")),
    ("bn", re.compile(r"[ঀ-৿]")),
    ("deva", re.compile(r"[ऀ-ॿ]")),
]

_MR_DEVA = {"आहे", "नाही", "माझा", "माझे", "माझी", "करा", "पाहिजे", "आणि", "होय", "नको", "भरायचे", "आहेत"}
_MR_LATIN = {"aahe", "ahe", "majha", "maza", "majhe", "kara", "pahije", "aani", "hoy", "nako", "bharaycha", "bharaychay"}
_HI_LATIN = {
    "hai", "hain", "kya", "nahi", "nahin", "mera", "meri", "mujhe", "karo", "karna", "kar", "ka", "ki", "ke",
    "haan", "ji", "bijli", "chahiye", "bhai", "aur", "ko", "mangao", "kholo", "bharna", "ruko",
    "theek", "thik", "batao", "wala", "kaise", "kahan", "raha", "rahi", "hoon",
}
# Split on spaces/punctuation, not \w: Indic vowel signs are not \w in Python.
_WORD = re.compile(r"[^\s\d.,!?;:'\"()\[\]\-|/]+")


def detect_language(text: str, default: str = "hi") -> str:
    if not text or not text.strip():
        return default
    for code, rx in _SCRIPTS:
        if rx.search(text):
            if code != "deva":
                return code
            words = set(_WORD.findall(text))
            return "mr" if words & _MR_DEVA else "hi"
    words = {w.casefold() for w in _WORD.findall(text)}
    if words & _MR_LATIN:
        return "mr"
    if len(words & _HI_LATIN) >= 1:
        return "hi"
    return "en"


def bcp47(lang: str) -> str:
    """'hi' -> 'hi-IN' for TTS engines."""
    return f"{lang}-IN" if lang in SUPPORTED else "en-IN"
