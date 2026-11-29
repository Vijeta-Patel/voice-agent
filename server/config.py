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

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    public_base_url: str = ""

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
        return bool(self.llm_provider and self.llm_api_key)

    @property
    def wispr_enabled(self) -> bool:
        return bool(self.wispr_api_key)

    @property
    def twilio_enabled(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token and self.twilio_phone_number)

    @property
    def redroid_list(self) -> list[str]:
        return [h.strip() for h in self.redroid_hosts.split(",") if h.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
