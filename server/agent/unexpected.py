"""handle_unexpected_screen: dismiss known popups ONCE; login/error/unknown -> stop and escalate.

Used by run_steps / Planner when a step's `expect` fails. Pure screen logic plus one tap; no LLM.
"""
import re
from dataclasses import dataclass, field
from typing import Literal

from server.core.models import Screen, UIElement
from server.devices.base import DeviceDriver

Kind = Literal["update", "rate", "permission", "location", "notifications", "ad", "login", "error", "unknown"]

# kind -> (screen text patterns, buttons to press in preference order)
_POPUPS: list[tuple[Kind, re.Pattern, tuple[str, ...]]] = [
    ("location", re.compile(r"access (this device'?s )?location|location permission|enable location|turn on location|"
                            r"deliver(y)? location", re.I),
     ("while using the app", "only this time", "allow only while using the app", "allow", "enable", "turn on")),
    ("notifications", re.compile(r"send you notifications|allow notifications|notification permission", re.I),
     ("don't allow", "dont allow", "not now", "deny", "no thanks")),
    ("permission", re.compile(r"\ballow\b.*\bto (access|take|record|make)|permission", re.I),
     ("while using the app", "only this time", "allow")),
    ("update", re.compile(r"update (available|now|required)|new version|update the app", re.I),
     ("not now", "later", "skip", "remind me later", "no thanks", "close", "cancel")),
    ("rate", re.compile(r"rate (us|this app|your experience)|enjoying|leave a review|how (was|would you rate)", re.I),
     ("not now", "later", "no thanks", "maybe later", "close", "remind me later", "cancel")),
    ("ad", re.compile(r"\b(offer|sale|% off|cashback|limited time|exclusive deal|sponsored|advertisement)\b", re.I),
     ("close", "skip", "no thanks", "not now", "dismiss", "×", "x", "✕")),
]
_LOGIN = re.compile(r"\b(log ?in|sign ?in|enter (your )?(mobile|phone) number|verify (your )?(mobile|phone)|"
                    r"create account|continue with google)\b", re.I)
_ERROR = re.compile(r"something went wrong|unable to|try again|no internet|connection (lost|error)|"
                    r"server error|has stopped|isn't responding|keeps stopping|error", re.I)


@dataclass
class UnexpectedResult:
    kind: Kind
    handled: bool  # True: popup dismissed, retry the step. False: stop and escalate.
    action: str = ""
    element: UIElement | None = None


@dataclass
class PopupMemory:
    """Per-session: each popup kind is dismissed at most once (avoid loops)."""
    dismissed: set[str] = field(default_factory=set)


def _button(screen: Screen, labels: tuple[str, ...], loose: bool = True) -> UIElement | None:
    clickable = [e for e in screen.elements if e.clickable or e.cls.endswith("Button")]
    for label in labels:
        for e in clickable:
            for f in (e.text, e.desc):
                if f and f.strip().casefold() == label:
                    return e
    if not loose:
        return None
    for label in labels:  # looser: label inside the button text
        if len(label) < 3:
            continue
        for e in clickable:
            if label in f"{e.text} {e.desc}".casefold():
                return e
    return None


def classify_screen(screen: Screen) -> tuple[Kind, UIElement | None]:
    text = screen.visible_text()
    if "permissioncontroller" in screen.package:  # system permission dialog
        kind: Kind = "location" if re.search("location", text, re.I) else (
            "notifications" if re.search("notification", text, re.I) else "permission")
        labels = next(p[2] for p in _POPUPS if p[0] == kind)
        return kind, _button(screen, labels)
    for kind, rx, labels in _POPUPS:
        if rx.search(text):
            # Shopping pages are full of "offer"/"% off": an ad counts only with an exact Close/Skip/× button.
            btn = _button(screen, labels, loose=kind != "ad")
            if btn is not None:
                return kind, btn
    if _ERROR.search(text):
        return "error", _button(screen, ("try again", "retry", "ok"))
    if _LOGIN.search(text):
        return "login", None
    return "unknown", None


async def handle_unexpected_screen(screen: Screen, device: DeviceDriver | None = None,
                                   memory: PopupMemory | None = None) -> UnexpectedResult:
    """Dismiss a known popup once (taps its button if a device is given). Anything else -> escalate."""
    kind, btn = classify_screen(screen)
    if kind in ("login", "error", "unknown") or btn is None:
        return UnexpectedResult(kind=kind, handled=False, action="stop and escalate")
    if memory is not None:
        if kind in memory.dismissed:
            return UnexpectedResult(kind=kind, handled=False, action=f"{kind} popup came back; escalate")
        memory.dismissed.add(kind)
    if device is not None:
        await device.tap(btn.id)
    return UnexpectedResult(kind=kind, handled=True, action=f"tap {btn.text or btn.desc}", element=btn)
