"""All settings. Every field has a default so the app starts with zero env vars (rule R4/R5)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    port: int = 3000
    redis_url: str = ""

    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""  # OpenAI-compatible endpoints only

    wispr_api_key: str = ""
    elevenlabs_api_key: str = ""  # speech-to-text fallback while Wispr API access is pending

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    public_base_url: str = ""
    # Verify X-Twilio-Signature on /telephony/incoming. Only turn off for a local demo behind the tunnel guard.
    twilio_verify_signature: bool = True

    adb_server_host: str = ""
    adb_server_port: int = 5037
    redroid_hosts: str = ""

    # Demo bill portal served by this app; Redroid reaches the host at its docker gateway.
    bill_site_url: str = "http://172.17.0.1:3000/demo/bill"

    payment_approval_limit: int = 2000
    stt_confidence_threshold: float = 0.6
    silence_reprompt_sec: int = 6
    silence_hangup_sec: int = 20

    @property
    def llm_enabled(self) -> bool:
        # The Claude Agent SDK uses the local Claude Code login, so it needs no key.
        return self.provider == "claude-agent-sdk" or bool(self.llm_api_key and self.provider)

    @property
    def provider(self) -> str:
        """LLM_PROVIDER if given, else worked out from the key's prefix (so only LLM_API_KEY is needed)."""
        if self.llm_provider.strip():
            return self.llm_provider.strip().casefold()
        k = self.llm_api_key.strip()
        for prefix, name in (("sk-ant-", "anthropic"), ("gsk_", "groq"), ("sk-or-", "openrouter"),
                             ("AIza", "gemini"), ("sk-", "openai")):
            if k.startswith(prefix):
                return name
        return "openai" if k and self.llm_base_url else ""

    @property
    def wispr_enabled(self) -> bool:
        return bool(self.wispr_api_key)

    @property
    def stt_provider(self) -> str:
        return "wispr" if self.wispr_api_key else ("elevenlabs" if self.elevenlabs_api_key else "")

    @property
    def twilio_enabled(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token and self.twilio_phone_number)

    @property
    def redroid_list(self) -> list[str]:
        return [h.strip() for h in self.redroid_hosts.split(",") if h.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
