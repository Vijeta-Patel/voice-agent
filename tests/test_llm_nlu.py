import asyncio
import json
from types import SimpleNamespace

from server.brain.nlu.intent import NLU
from server.brain.nlu.llm import LLMNLU


class FakeMessages:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    async def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.payload, Exception):
            raise self.payload
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(self.payload))])


def llm_with(payload):
    llm = LLMNLU("test-key")
    llm.client = SimpleNamespace(messages=FakeMessages(payload))
    return llm


def test_llm_used_when_rules_unsure():
    llm = llm_with({"intent": "device_task", "provider": "", "consumer_no": "", "app": "YouTube", "otp": "",
                    "items": [], "confidence": 0.95})
    r = asyncio.run(NLU(llm).parse("youtube pe bhajan lagao"))
    assert r.intent == "device_task" and r.slots.app == "YouTube"
    kw = llm.client.messages.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_config"]["format"]["type"] == "json_schema"


def test_llm_error_falls_back_to_rules_and_skipped_when_sure():
    llm = llm_with(RuntimeError("down"))
    assert asyncio.run(NLU(llm).parse("asdf")).intent == "unknown"
    assert asyncio.run(NLU(llm).parse("whatsapp kholo")).intent == "open_app"
    assert len(llm.client.messages.calls) == 1  # confident rule result: no LLM call


def test_tool_nlu_for_other_providers():
    from server.brain.llm import ToolCall
    from server.brain.nlu.llm import ToolNLU

    class FakeLLM:
        name = "fake"

        async def choose(self, system, user, tools):
            assert tools[0]["name"] == "classify"
            return ToolCall("classify", {"intent": "pay_bill", "consumer_no": "12 34 56", "items": [], "confidence": 0.8})
    r = asyncio.run(ToolNLU(FakeLLM()).parse("bill", "hi"))
    assert r.intent == "pay_bill" and r.slots.consumer_no == "123456" and r.slots.app is None
