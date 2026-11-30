"""Turn a raw UI dump (uiautomator XML or companion-app JSON) into one Screen format, and find elements in it."""
import re
import unicodedata
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from typing import Any

from server.core.models import Screen, UIElement

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


def _parse_bounds(raw: str) -> tuple[int, int, int, int]:
    m = _BOUNDS_RE.search(raw or "")
    return tuple(int(v) for v in m.groups()) if m else (0, 0, 0, 0)  # type: ignore[return-value]


def _is_editable(cls: str) -> bool:
    return "EditText" in cls or "AutoCompleteTextView" in cls


def parse_uiautomator_xml(xml_text: str) -> Screen:
    # `uiautomator dump /dev/tty` appends a status line after the XML.
    start, end = xml_text.find("<"), xml_text.rfind(">")
    if start == -1 or end == -1:
        raise ValueError("no XML in uiautomator output")
    root = ET.fromstring(xml_text[start : end + 1])

    elements: list[UIElement] = []
    package = ""
    width = height = 0
    for node in root.iter("node"):
        a = node.attrib
        bounds = _parse_bounds(a.get("bounds", ""))
        width, height = max(width, bounds[2]), max(height, bounds[3])
        package = package or a.get("package", "")
        text, desc = a.get("text", ""), a.get("content-desc", "")
        clickable = a.get("clickable") == "true"
        scrollable = a.get("scrollable") == "true"
        cls = a.get("class", "")
        # Keep nodes that carry meaning or can be acted on; drop empty layout containers.
        if not (text or desc or clickable or scrollable or _is_editable(cls)):
            continue
        elements.append(
            UIElement(
                id=f"n{len(elements)}",
                text=text,
                desc=desc,
                resource_id=a.get("resource-id", ""),
                cls=cls.rsplit(".", 1)[-1],
                bounds=bounds,
                clickable=clickable,
                editable=_is_editable(cls),
                scrollable=scrollable,
                password=a.get("password") == "true",
            )
        )
    return Screen(package=package, width=width, height=height, elements=elements)


def parse_app_json(data: dict[str, Any]) -> Screen:
    """Companion app already sends contract 7.2 JSON; validate it."""
    return Screen.model_validate(data)


def parse_ui_tree(raw: str | dict, source: str) -> Screen:
    if source == "adb":
        return parse_uiautomator_xml(raw if isinstance(raw, str) else str(raw))
    if source == "app":
        return parse_app_json(raw if isinstance(raw, dict) else {})
    raise ValueError(f"unknown source {source!r}")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").casefold().strip()
    return re.sub(r"\s+", " ", s)


def find_element(screen: Screen, query: str, *, clickable_first: bool = True, min_ratio: float = 0.75) -> UIElement | None:
    """Find by element id, text, content-desc or resource-id. Exact > prefix/substring > fuzzy."""
    q = _norm(query)
    if not q:
        return None
    direct = screen.get(query)
    if direct:
        return direct

    def fields(e: UIElement) -> list[str]:
        rid = e.resource_id.rsplit("/", 1)[-1].replace("_", " ")
        return [f for f in (_norm(e.text), _norm(e.desc), _norm(rid)) if f]

    def pick(cands: list[UIElement]) -> UIElement | None:
        if not cands:
            return None
        if clickable_first:
            cands.sort(key=lambda e: not e.clickable)
        return cands[0]

    exact = [e for e in screen.elements if q in fields(e)]
    if found := pick(exact):
        return found
    partial = [e for e in screen.elements if any(q in f or f in q for f in fields(e) if len(f) > 1)]
    if found := pick(partial):
        return found
    scored = [
        (max(SequenceMatcher(None, q, f).ratio() for f in fields(e)), e)
        for e in screen.elements
        if fields(e)
    ]
    scored = [(r, e) for r, e in scored if r >= min_ratio]
    if not scored:
        return None
    scored.sort(key=lambda t: (-t[0], not t[1].clickable))
    return scored[0][1]
