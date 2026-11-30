"""FastAPI app. Starts with zero env vars and zero devices (docs/planning/requirements.md R4/R5)."""


import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from server.channels.dashboard import routes as dashboard_routes
from server.channels.mcp.server import mcp
from server.channels.phone_call import routes as phone_call_routes
from server.channels.phone_call.vad import webrtcvad
from server.channels.talk import routes as talk_routes
from server.core.config import get_settings
from server.core.tunnel_guard import TunnelGuard
from server.demo import routes as demo_routes
from server.devices import routes as device_routes
from server.devices.registry import registry
from server.session.redis_store import make_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


log = logging.getLogger("main")


DASHBOARD_DIR = Path(__file__).parent / "channels" / "dashboard" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    app.state.sessions = await make_store(s.redis_url)
    await registry.refresh_adb()
    log.info(
        "started: sessions=%s llm=%s wispr=%s twilio=%s devices=%d",
        app.state.sessions.kind, s.llm_enabled, s.wispr_enabled, s.twilio_enabled, len(registry.list()),
    )
    yield


app = FastAPI(title="Voice Agent for Bharat", lifespan=lifespan)


app.add_middleware(TunnelGuard)
for _routes in (device_routes, dashboard_routes, talk_routes, phone_call_routes, demo_routes):
    app.include_router(_routes.router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/config")
async def api_config() -> dict:
    s = get_settings()
    return {
        "wispr": s.wispr_enabled,
        "stt": s.stt_provider,
        "llm": s.llm_enabled,
        "twilio": s.twilio_enabled,
        "redis": getattr(app.state, "sessions", None) is not None and app.state.sessions.kind == "redis",
        "redroid": len(s.redroid_list),
        "devices": len(registry.list()),
        "payment_approval_limit": s.payment_approval_limit,
        "llm_provider": s.provider if s.llm_enabled else "",
        "vad": "webrtcvad" if webrtcvad is not None else "energy",
    }


app.mount("/mcp", mcp.sse_app())  # MCP clients connect to /mcp/sse


app.mount("/static", StaticFiles(directory=DASHBOARD_DIR), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(DASHBOARD_DIR / "index.html")
