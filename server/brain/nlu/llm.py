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


class LLMNLU:
    def __init__(self, api_key: str, model: str = "") -> None:
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=8.0, max_retries=1)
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
        data = json.loads(next(b.text for b in resp.content if b.type == "text"))
        digits = lambda s: "".join(ch for ch in s if ch.isdigit()) or None  # noqa: E731
        return NLUResult(
            intent=data["intent"],
            slots=Slots(
                provider=data["provider"] or None,
                consumer_no=digits(data["consumer_no"]),
                app=data["app"] or None,
                otp=digits(data["otp"]),
                items=[Item(name=i["name"].casefold(), qty=max(1, i["qty"])) for i in data["items"]],
            ),
            confidence=max(0.0, min(1.0, float(data["confidence"]))),
            lang=lang,
        )


def make_llm_nlu() -> LLMNLU | None:
    s = get_settings()
    if not s.llm_enabled:
        return None
    if s.llm_provider.casefold() != "anthropic":
        log.warning("LLM_PROVIDER=%s not supported for NLU; using rules only", s.llm_provider)
        return None
    return LLMNLU(s.llm_api_key, s.llm_model)
