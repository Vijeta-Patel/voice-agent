"""LLMNLU (optional): used only when LLM_PROVIDER=anthropic and LLM_API_KEY are set, and only when the rules
are unsure (confidence < 0.9). Any error -> NLU falls back to the rule result. Output is schema-constrained JSON."""
import json
import logging

import anthropic

from ...config import get_settings
from ...models import Item, NLUResult, Slots

log = logging.getLogger("llm_nlu")
DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM = """You classify one spoken request from an elderly Indian phone user (Hindi, Hinglish, English or another
Indian language; text came from speech-to-text and may contain errors).
Intents: pay_bill (electricity bill), order_groceries, find_app (user can't find an app), open_app,
device_task (anything else to do on the phone), help, stop, unknown.
Slots: provider (electricity board), consumer_no (digits only), items (grocery name in English + qty),
app (app name as shown on the phone, e.g. "WhatsApp"), otp (digits only). Leave unknown slots empty.
confidence: 0..1, how sure you are of the intent. If the text is garbled or ambiguous use "unknown" with low confidence."""

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["pay_bill", "order_groceries", "find_app", "open_app",
                                              "device_task", "help", "stop", "unknown"]},
        "provider": {"type": "string"},
        "consumer_no": {"type": "string"},
        "app": {"type": "string"},
        "otp": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "qty": {"type": "integer"}},
            "required": ["name", "qty"], "additionalProperties": False}},
        "confidence": {"type": "number"},
    },
    "required": ["intent", "provider", "consumer_no", "app", "otp", "items", "confidence"],
    "additionalProperties": False,
}


def _to_result(data: dict, lang: str) -> NLUResult:
    digits = lambda s: "".join(ch for ch in str(s or "") if ch.isdigit()) or None  # noqa: E731
    return NLUResult(
        intent=data.get("intent", "unknown"),
        slots=Slots(
            provider=data.get("provider") or None,
            consumer_no=digits(data.get("consumer_no")),
            app=data.get("app") or None,
            otp=digits(data.get("otp")),
            items=[Item(name=str(i["name"]).casefold(), qty=max(1, int(i.get("qty", 1))))
                   for i in data.get("items") or [] if i.get("name")],
        ),
        confidence=max(0.0, min(1.0, float(data.get("confidence", 0)))),
        lang=lang,
    )


class ToolNLU:
    """Any provider from brain/llm.py (OpenAI-compatible etc.): one `classify` tool call with SCHEMA as parameters."""

    def __init__(self, llm) -> None:
        self.llm = llm

    async def parse(self, text: str, lang: str, state: str | None = None) -> NLUResult:
        call = await self.llm.choose(
            SYSTEM + "\nAlways answer by calling the classify tool exactly once.",
            f"Dialog state: {state or 'IDLE'}\nUser said: {text}",
            [{"name": "classify", "description": "Report the intent and slots of the user's request.",
              "parameters": SCHEMA}],
        )
        if call is None or call.name != "classify":
            raise RuntimeError("LLM did not classify")
        return _to_result(call.args, lang)


class LLMNLU:
    def __init__(self, api_key: str, model: str = "") -> None:
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=15.0, max_retries=1)
        self.model = model or DEFAULT_MODEL

    async def parse(self, text: str, lang: str, state: str | None = None) -> NLUResult:
        resp = await self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": f"Dialog state: {state or 'IDLE'}\nUser said: {text}"}],
        )
        if resp.stop_reason != "end_turn":
            raise RuntimeError(f"LLM stopped: {resp.stop_reason}")
        return _to_result(json.loads(next(b.text for b in resp.content if b.type == "text")), lang)


def make_llm_nlu() -> LLMNLU | ToolNLU | None:
    s = get_settings()
    if not s.llm_enabled:
        return None
    if s.llm_provider.strip().casefold() in ("anthropic", "claude"):
        return LLMNLU(s.llm_api_key, s.llm_model)  # structured outputs
    from ..llm import get_llm  # teammate's multi-provider client
    llm = get_llm()
    return ToolNLU(llm) if llm is not None else None
