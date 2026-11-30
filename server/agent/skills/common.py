"""Small Step builders shared by the scripted skills."""
import asyncio
import re

from server.agent.prompts import t
from server.agent.skills.base import Step
from server.core.models import Screen
from server.devices.adb_driver import AdbDriver
from server.devices.base import DeviceDriver, DeviceError
from server.devices.ui_tree import find_element


async def open_url(dev: DeviceDriver, url: str) -> None:
    if hasattr(dev, "open_url"):
        await dev.open_url(url)  # type: ignore[attr-defined]
    elif isinstance(dev, AdbDriver):
        m = re.match(r"https?://(localhost|127\.0\.0\.1)(?::(\d+))?", url)
        if m:  # USB phone: make the phone's localhost:PORT reach this server's port
            port = m.group(2) or "80"
            await dev._adb("reverse", f"tcp:{port}", f"tcp:{port}")
        await dev._shell("am", "start", "-a", "android.intent.action.VIEW", "-d", url)
    else:
        raise DeviceError("this device cannot open URLs")


def has_text(*words: str):
    rx = re.compile("|".join(re.escape(w) for w in words), re.I)
    return lambda s: bool(rx.search(s.visible_text()))


def has_label(*labels: str):
    """Some element's whole text/desc equals one of `labels` (case-sensitive): "ADD" won't match "Address"."""
    want = set(labels)
    return lambda s: any(e.text.strip() in want or e.desc.strip() in want for e in s.elements)


_HOME_PKGS = ("launcher", "com.miui.home", "com.android.systemui", "trebuchet", ".home")


def is_home(screen: Screen) -> bool:
    return not screen.package or any(k in screen.package for k in _HOME_PKGS)


def in_package(pkg: str):
    return lambda s: s.package == pkg


async def tap_text(dev: DeviceDriver, *queries: str) -> None:
    screen = await dev.get_screen()
    for q in queries:
        el = find_element(screen, q)
        if el is not None:
            await dev.tap(el.id)
            return
    raise DeviceError(f"none of {queries} on screen")


async def type_into(dev: DeviceDriver, field: str, text: str, submit: bool = False) -> None:
    screen = await dev.get_screen()
    el = find_element(screen, field) if field else None
    if el is None or not el.editable:
        el = next((e for e in screen.elements if e.editable), None)
    if el is None:
        raise DeviceError("no text box on screen")
    await dev.tap(el.id)
    await asyncio.sleep(0.3)
    if isinstance(dev, AdbDriver) and (el.text or "").strip():
        # Clear what's already there ("milk" from the last search): end of field, then delete.
        await dev._shell("input", "keyevent", "123", *(["67"] * min(64, len(el.text) + 4)))
    await dev.type(text, None)
    if isinstance(dev, AdbDriver):
        if submit:
            await dev._shell("input", "keyevent", "66")  # ENTER
        else:
            await dev._shell("input", "keyevent", "111")  # hide the keyboard so it can't cover the next button


def open_step(app: str, pkg: str | None, lang: str) -> Step:
    return Step(
        say=t("announce_open", lang, app=app),
        action=lambda d: d.open_app(pkg or app),
        expect=in_package(pkg) if pkg else (lambda s: not is_home(s)),
        label=f"open_app {app}",
    )


def tap_step(what_spoken: str, queries: tuple[str, ...], expect, lang: str) -> Step:
    return Step(say=t("announce_tap", lang, what=what_spoken),
                action=lambda d: tap_text(d, *queries), expect=expect, label=f"tap {queries[0]}")


def type_step(what_spoken: str, field: str, text: str, expect, lang: str, submit: bool = False) -> Step:
    return Step(say=t("announce_type", lang, what=what_spoken),
                action=lambda d: type_into(d, field, text, submit), expect=expect, label=f"type {text!r}")


_AMOUNT = re.compile(r"₹\s?([\d,]+(?:\.\d{1,2})?)|rs\.?\s?([\d,]+(?:\.\d{1,2})?)", re.I)


def parse_amounts(text: str) -> list[float]:
    return [float((a or b).replace(",", "")) for a, b in _AMOUNT.findall(text)]


def screen_field(screen: Screen, label: str) -> str | None:
    """'Amount' -> the text of the element right after the one labelled 'Amount' (label/value pairs)."""
    els = [e for e in screen.elements if e.text or e.desc]
    for i, e in enumerate(els):
        txt = (e.text or e.desc).strip()
        if txt.casefold().rstrip(":") == label.casefold():
            return (els[i + 1].text or els[i + 1].desc).strip() if i + 1 < len(els) else None
        if txt.casefold().startswith(label.casefold() + ":"):
            return txt.split(":", 1)[1].strip()
    return None
