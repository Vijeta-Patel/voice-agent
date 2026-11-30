"""Tests never use real keys or devices from a developer's .env: every integration is off unless a test turns it on."""
import os

for _k in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "WISPR_API_KEY", "ELEVENLABS_API_KEY",
           "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "PUBLIC_BASE_URL", "REDROID_HOSTS",
           "REDIS_URL", "ADB_SERVER_HOST"):
    os.environ[_k] = ""
os.environ["BILL_SITE_URL"] = "http://172.17.0.1:3000/demo/bill"
os.environ["TWILIO_VERIFY_SIGNATURE"] = "true"
