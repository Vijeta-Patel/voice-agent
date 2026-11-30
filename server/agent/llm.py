"""Tool-calling LLM behind one small interface (requirements: any provider, key optional, never in the repo).

    llm = get_llm()            # None when LLM_PROVIDER / LLM_API_KEY are not set
    call = await llm.choose(system, user_text, tools)   # -> ToolCall | None  (exactly one tool per step)

Providers:
  - LLM_PROVIDER=anthropic   official SDK, default model claude-opus-5-5
  - LLM_PROVIDER=openai      any OpenAI-compatible /chat/completions endpoint (OpenAI, Groq, OpenRouter, Gemini's
                             OpenAI endpoint, a local server): set LLM_BASE_URL for anything but api.openai.com
Tools are given once in a neutral shape: {"name", "description", "parameters": <JSON schema>}.
"""
import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from server.core.config import get_settings

log = logging.getLogger("llm")

ANTHROPIC_DEFAULT_MODEL = "claude-opus-5-5"
OPENAI_DEFAULT_MODEL = "gpt-4o-mini"
# Default model per OpenAI-compatible provider, so LLM_API_KEY alone is enough (LLM_MODEL overrides).
DEFAULT_MODELS = {"openai": "gpt-4o-mini", "groq": "openai/gpt-oss-120b",
                  "openrouter": "openai/gpt-4o-mini", "gemini": "gemini-2.0-flash"}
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
        for attempt in range(4):
            try:
                async with httpx.AsyncClient(timeout=60) as c:
                    r = await c.post(f"{self.base_url}/chat/completions", json=body,
                                     headers={"Authorization": f"Bearer {self.api_key}"})
            except httpx.HTTPError as e:
                raise LLMError(f"LLM unreachable: {e}") from e
            if r.status_code != 429 or attempt == 3:
                break
            # Free tiers (Groq) limit tokens per minute: wait as told, then retry instead of failing the task.
            try:
                wait = float(r.headers.get("retry-after", "5"))
            except ValueError:
                wait = 5.0
            log.info("LLM rate limited; retrying in %.1fs", min(wait, 20))
            await asyncio.sleep(min(wait, 20))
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


class AgentSDKLLM:
    """Claude through the Claude Agent SDK (runs on the machine's Claude Code login; no API key).
    No built-in tools are enabled: Claude only answers with the one action it picks, as JSON."""

    name = "claude-agent-sdk"

    def __init__(self, model: str = "") -> None:
        self.model = model or "claude-sonnet-5-5"

    async def choose(self, system: str, user: str, tools: list[dict]) -> ToolCall | None:
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeAgentOptions,
            TextBlock,
            query,
        )

        spec = "\n".join(f"- {t['name']}: {t['description']} Arguments (JSON schema): {json.dumps(t['parameters'])}"
                         for t in tools)
        prompt = (f"{user}\n\nAvailable actions:\n{spec}\n\nReply with ONLY one JSON object and nothing else: "
                  '{"name": "<action name>", "args": {...}}')
        options = ClaudeAgentOptions(system_prompt=system, allowed_tools=[], max_turns=3, model=self.model)
        text = ""
        try:
            async for msg in query(prompt=prompt, options=options):
                if isinstance(msg, AssistantMessage):
                    text += "".join(b.text for b in msg.content if isinstance(b, TextBlock))
        except Exception as e:  # noqa: BLE001 - CLI missing, not logged in, network, turn limit
            if "{" not in text:  # no usable answer at all
                raise LLMError(f"Claude Agent SDK failed: {e}") from e
        start = text.find("{")
        if start < 0:
            return ToolCall(name="", text=text.strip()) if text.strip() else None
        try:  # the FIRST complete JSON object; anything after it (a second object, prose) is ignored
            data, _ = json.JSONDecoder().raw_decode(text[start:])
        except json.JSONDecodeError as e:
            raise LLMError(f"Claude Agent SDK returned invalid JSON: {text[:120]}") from e
        if not isinstance(data, dict):
            raise LLMError("Claude Agent SDK returned a non-object")
        args = data.get("args") if isinstance(data.get("args"), dict) else {}
        return ToolCall(name=str(data.get("name", "")), args=args, text="")


def get_llm() -> LLM | None:
    if _override is not None:
        return _override
    s = get_settings()
    if not s.llm_enabled:
        return None
    provider = s.provider
    if provider == "claude-agent-sdk":
        return AgentSDKLLM(s.llm_model)
    if provider in ("anthropic", "claude"):
        return AnthropicLLM(s.llm_api_key, s.llm_model)
    base = s.llm_base_url or OPENAI_BASE_URLS.get(provider, "")
    if not base:
        log.warning("unknown LLM_PROVIDER %r and no LLM_BASE_URL; LLM disabled", s.llm_provider)
        return None
    return OpenAICompatLLM(s.llm_api_key, s.llm_model or DEFAULT_MODELS.get(provider, OPENAI_DEFAULT_MODEL), base)
