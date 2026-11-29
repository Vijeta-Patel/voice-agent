"""Tool-calling LLM behind one small interface (requirements: any provider, key optional, never in the repo).

    llm = get_llm()            # None when LLM_PROVIDER / LLM_API_KEY are not set
    call = await llm.choose(system, user_text, tools)   # -> ToolCall | None  (exactly one tool per step)

Providers:
  - LLM_PROVIDER=anthropic   official SDK, default model claude-opus-5-5
  - LLM_PROVIDER=openai      any OpenAI-compatible /chat/completions endpoint (OpenAI, Groq, OpenRouter, Gemini's
                             OpenAI endpoint, a local server): set LLM_BASE_URL for anything but api.openai.com
Tools are given once in a neutral shape: {"name", "description", "parameters": <JSON schema>}.
"""
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from ..config import get_settings

log = logging.getLogger("llm")

ANTHROPIC_DEFAULT_MODEL = "claude-opus-5-5"
OPENAI_DEFAULT_MODEL = "gpt-4o-mini"
OPENAI_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    text: str = ""  # any prose the model wrote alongside the call


class LLM(Protocol):
    name: str

    async def choose(self, system: str, user: str, tools: list[dict]) -> ToolCall | None: ...


class AnthropicLLM:
    name = "anthropic"

    def __init__(self, api_key: str, model: str = "") -> None:
        import anthropic  # imported lazily: no key, no client

        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=60, max_retries=2)
        self.model = model or ANTHROPIC_DEFAULT_MODEL

    async def choose(self, system: str, user: str, tools: list[dict]) -> ToolCall | None:
        a = self._anthropic
        try:
            resp = await self.client.beta.messages.create(
                model=self.model,
                max_tokens=4096,
                system=system,
                messages=[{"role": "user", "content": user}],
                tools=[{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                       for t in tools],
                tool_choice={"type": "auto", "disable_parallel_tool_use": True},
                output_config={"effort": "low"},  # one short decision per screen; keep each step fast
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except a.APIConnectionError as e:
            raise LLMError(f"LLM unreachable: {e}") from e
        except a.RateLimitError as e:
            raise LLMError("LLM rate limited") from e
        except a.APIStatusError as e:
            raise LLMError(f"LLM error {e.status_code}: {e.message}") from e
        if resp.stop_reason == "refusal":
            raise LLMError("LLM declined this request")
        if resp.stop_reason == "max_tokens":
            raise LLMError("LLM reply was cut off; not acting on a partial tool call")
        text = " ".join(b.text for b in resp.content if b.type == "text").strip()
        for b in resp.content:
            if b.type == "tool_use":
                args = b.input if isinstance(b.input, dict) else {}
                return ToolCall(name=b.name, args=args, text=text)
        return ToolCall(name="", text=text) if text else None


class OpenAICompatLLM:
    name = "openai"

    def __init__(self, api_key: str, model: str = "", base_url: str = "") -> None:
        self.api_key = api_key
        self.model = model or OPENAI_DEFAULT_MODEL
        self.base_url = (base_url or OPENAI_BASE_URLS["openai"]).rstrip("/")

    async def choose(self, system: str, user: str, tools: list[dict]) -> ToolCall | None:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "tools": [{"type": "function", "function": t} for t in tools],
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        }
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(f"{self.base_url}/chat/completions", json=body,
                                 headers={"Authorization": f"Bearer {self.api_key}"})
        except httpx.HTTPError as e:
            raise LLMError(f"LLM unreachable: {e}") from e
        if r.status_code != 200:
            raise LLMError(f"LLM error {r.status_code}: {r.text[:200]}")
        try:
            choice = (r.json().get("choices") or [{}])[0]
        except (ValueError, AttributeError) as e:
            raise LLMError(f"LLM returned invalid JSON: {r.text[:120]}") from e
        if choice.get("finish_reason") == "length":
            raise LLMError("LLM reply was cut off; not acting on a partial tool call")
        msg = choice.get("message") or {}
        text = (msg.get("content") or "").strip()
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            return ToolCall(name=fn.get("name", ""), args=args if isinstance(args, dict) else {}, text=text)
        return ToolCall(name="", text=text) if text else None


_override: LLM | None = None


def set_llm(llm: LLM | None) -> None:
    """Tests (and a future settings page) can swap the LLM."""
    global _override
    _override = llm


def get_llm() -> LLM | None:
    if _override is not None:
        return _override
    s = get_settings()
    if not s.llm_enabled:
        return None
    provider = s.llm_provider.strip().casefold()
    if provider in ("anthropic", "claude"):
        return AnthropicLLM(s.llm_api_key, s.llm_model)
    base = s.llm_base_url or OPENAI_BASE_URLS.get(provider, "")
    if not base:
        log.warning("unknown LLM_PROVIDER %r and no LLM_BASE_URL; LLM disabled", s.llm_provider)
        return None
    return OpenAICompatLLM(s.llm_api_key, s.llm_model, base)
