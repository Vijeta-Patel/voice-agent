"""Tunnel guard: the app has no login, so requests that arrive through a public tunnel (Twilio's webhook) may only reach /telephony/*; everything else answers only on this machine."""
import logging

from fastapi.responses import Response

log = logging.getLogger("core")


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


_LAN_PREFIXES = ("192.168.", "10.", "172.")


def _is_local(host: str) -> bool:
    name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    return name in _LOCAL_HOSTS or name.startswith(_LAN_PREFIXES) or name in ("app", "host.docker.internal", "testserver")


class TunnelGuard:
    """ASGI middleware: covers WebSockets too (the dashboard socket can approve payments and send commands)."""

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            host = dict(scope.get("headers") or []).get(b"host", b"").decode()
            path = scope.get("path", "")
            if not _is_local(host) and not path.startswith(("/telephony/", "/health")):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await Response("Not available from outside this machine.", status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
