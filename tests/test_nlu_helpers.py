import pytest

from server.agent.nlu.lang import detect_language
from server.agent.nlu.numbers import (
    amount_to_speech,
    group_digits_for_speech,
    indian_grouping,
    normalize_spoken_number,
)
from server.agent.nlu.rules import classify_yes_no, is_stop_command
from server.agent.prompts import PROMPTS, t


@pytest.mark.parametrize(
    "spoken,expected",
    [
        ("double five", "55"),
        ("triple zero", "000"),
        ("teen char saat", "347"),
        ("ek sau bees", "120"),
        ("mera number 123 456 hai", "123456"),
        ("one two three four", "1234"),
        ("twenty five", "25"),
        ("double 5 7", "557"),
        ("ek do teen, chaar paanch chhah", "123456"),
        ("तीन चार सात", "347"),
        ("१२३४५६", "123456"),
        ("do hazaar paanch sau", "2500"),
        ("don pach saha", "256"),  # Marathi
        ("nine double eight seven", "9887"),
        ("kuch nahi", ""),
    ],
)
def test_normalize_spoken_number(spoken, expected):
    assert normalize_spoken_number(spoken) == expected


def test_group_digits_for_speech():
    assert group_digits_for_speech("123456789") == "1 2 3, 4 5 6, 7 8 9"
    assert group_digits_for_speech("12345") == "1 2 3, 4 5"
    assert group_digits_for_speech("1 2-3") == "1 2 3"


def test_amount_to_speech():
    assert amount_to_speech(1240, "hi") == "ek hazaar do sau chalees rupaye"
    assert amount_to_speech(1240, "en") == "one thousand two hundred forty rupees"
    assert amount_to_speech(99, "hi") == "ninyaanve rupaye"
    assert amount_to_speech(150000, "en") == "one lakh fifty thousand rupees"
    assert amount_to_speech(1240, "ta") == "₹1,240"
    assert indian_grouping(1234567) == "12,34,567"


@pytest.mark.parametrize(
    "text,lang",
    [
        ("bijli ka bill bharna hai", "hi"),
        ("मुझे बिजली का बिल भरना है", "hi"),
        ("मला वीज बिल भरायचे आहे", "mr"),
        ("majha bill bharaycha aahe", "mr"),
        ("I want to pay my electricity bill", "en"),
        ("மின் கட்டணம் செலுத்த வேண்டும்", "ta"),
        ("కరెంట్ బిల్లు కట్టాలి", "te"),
        ("ಕರೆಂಟ್ ಬಿಲ್ ಕಟ್ಟಬೇಕು", "kn"),
        ("বিদ্যুতের বিল দিতে চাই", "bn"),
        ("", "hi"),
    ],
)
def test_detect_language(text, lang):
    assert detect_language(text) == lang


@pytest.mark.parametrize(
    "text,expected",
    [
        ("haan", "yes"), ("haan ji", "yes"), ("हाँ", "yes"), ("theek hai, kar do", "yes"), ("yes please", "yes"),
        ("होय", "yes"), ("ஆம்", "yes"),
        ("nahi", "no"), ("नहीं", "no"), ("no", "no"), ("mat karo", "no"), ("नको", "no"),
        ("haan nahi", "unclear"), ("", "unclear"), ("aaj mausam accha hai", "unclear"),
    ],
)
def test_classify_yes_no(text, expected):
    assert classify_yes_no(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("ruko", True), ("Stop!", True), ("band karo yaar", True), ("रुको", True), ("cancel it", True),
        ("थांबा", True), ("நிறுத்து", True), ("bill bharna hai", False), ("band", False),
    ],
)
def test_is_stop_command(text, expected):
    assert is_stop_command(text) is expected


def test_prompts_have_hi_and_en_and_format():
    for key, table in PROMPTS.items():
        assert "hi" in table and "en" in table, key
    assert t("confirm_number", "hi", digits="1 2 3") == "Aapne kaha: 1 2 3. Kya yeh sahi hai? Haan ya nahi boliye."
    assert t("greet", "ta").startswith("Hello")  # falls back to English
