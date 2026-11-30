"""Shared data contracts (docs/planning/requirements.md section 7). Change only with both people agreeing."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

Bounds = tuple[int, int, int, int]  # x1, y1, x2, y2


class UIElement(BaseModel):
    id: str
    text: str = ""
    desc: str = ""
    resource_id: str = ""
    cls: str = ""
    bounds: Bounds = (0, 0, 0, 0)
    clickable: bool = False
    editable: bool = False
    scrollable: bool = False
    password: bool = False

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2


class Screen(BaseModel):
    package: str = ""
    activity: str = ""
    width: int = 0
    height: int = 0
    elements: list[UIElement] = Field(default_factory=list)

    def get(self, element_id: str) -> UIElement | None:
        return next((e for e in self.elements if e.id == element_id), None)

    def visible_text(self) -> str:
        return " | ".join(t for e in self.elements for t in (e.text, e.desc) if t)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- Dashboard events (7.4) ----
class StepEvent(BaseModel):
    type: Literal["step"] = "step"
    ts: str = Field(default_factory=now_iso)
    session_id: str = ""
    say: str = ""
    action: str = ""
    result: Literal["ok", "fail", "skipped"] = "ok"
    png_b64: str | None = None


class ScreenEvent(BaseModel):
    type: Literal["screen"] = "screen"
    png_b64: str
    highlight: Bounds | None = None


class StateEvent(BaseModel):
    type: Literal["state"] = "state"
    state: str


class ApprovalNeededEvent(BaseModel):
    type: Literal["approval_needed"] = "approval_needed"
    amount: float
    payee: str = ""
    session_id: str = ""  # lets the dashboard approve exactly this payment


class TranscriptEvent(BaseModel):
    type: Literal["transcript"] = "transcript"
    who: Literal["user", "agent"]
    text: str
    lang: str = "hi"


# ---- NLU output ----
Intent = Literal["pay_bill", "order_groceries", "find_app", "open_app", "device_task", "help", "stop", "unknown"]


class Item(BaseModel):
    name: str
    qty: int = 1


class Slots(BaseModel):
    provider: str | None = None
    consumer_no: str | None = None
    items: list[Item] = Field(default_factory=list)
    app: str | None = None
    otp: str | None = None


class NLUResult(BaseModel):
    intent: Intent = "unknown"
    slots: Slots = Field(default_factory=Slots)
    confidence: float = 0.0
    lang: str = "hi"


# ---- Session ----
class Session(BaseModel):
    id: str
    lang: str = "hi"
    channel: Literal["call", "app", "dashboard"] = "dashboard"
    device_id: str | None = None
    state: str = "GREET"
    intent: Intent = "unknown"
    slots: Slots = Field(default_factory=Slots)
    failed_hearings: int = 0
    yes_no_mode: bool = False
    payment_attempted: bool = False
    pending_approval: float | None = None
    cancelled: bool = False
