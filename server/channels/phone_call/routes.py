"""Phone-call channel (Twilio). Built and tested on fakes; a live call needs a paid Twilio account. The call simulator runs the same dialog without Twilio."""
import logging

from fastapi import (
    APIRouter,
    HTTPException,
    Request,
    WebSocket,
)
from fastapi.responses import Response

from server.channels.phone_call.callsim import run_callsim
from server.channels.phone_call.twilio_gateway import (
    TwilioCall,
    incoming_twiml,
    valid_signature,
)
from server.core.config import get_settings

log = logging.getLogger("phone_call")

router = APIRouter()


@router.post("/telephony/incoming")
async def telephony_incoming(request: Request) -> Response:
    """Twilio voice webhook. Verifies X-Twilio-Signature when TWILIO_AUTH_TOKEN and PUBLIC_BASE_URL are set."""
    s = get_settings()
    # Signature covers EVERY posted field, including empty ones: parse the raw body, keep blanks.
    from urllib.parse import parse_qsl
    raw = (await request.body()).decode()
    form = dict(parse_qsl(raw, keep_blank_values=True))
    base = s.public_base_url.rstrip("/")
    if s.twilio_auth_token and base:
        sig = request.headers.get("x-twilio-signature", "")
        if s.twilio_verify_signature and not valid_signature(s.twilio_auth_token, base + "/telephony/incoming", form, sig):
            # Diagnose: which URL did Twilio actually sign? (typo/space/slash in the console URL)
            seen = str(request.url).replace("http://", "https://", 1)
            variants = {"as received": seen, "trailing slash": base + "/telephony/incoming/",
                        "leading space": " " + base + "/telephony/incoming"}
            hit = [k for k, u in variants.items() if valid_signature(s.twilio_auth_token, u, form, sig)]
            log.warning("bad Twilio signature: expected URL %s; matches %s; received %s; %d fields: %s",
                        base + "/telephony/incoming", hit or "none", seen, len(form), sorted(form))
            log.warning("AccountSid in request %s the one in .env (request ...%s, .env ...%s)",
                        "MATCHES" if form.get("AccountSid") == s.twilio_account_sid else "DIFFERS FROM",
                        form.get("AccountSid", "")[-6:], s.twilio_account_sid[-6:])
            raise HTTPException(403, "bad Twilio signature")
    if not base:
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        base = f"{'https' if proto == 'https' else 'http'}://{request.headers.get('host', request.url.netloc)}"
    xml = incoming_twiml(base, caller=form.get("From", ""), call_sid=form.get("CallSid", ""))
    return Response(xml, media_type="application/xml")


@router.post("/telephony/stream-status")
async def telephony_stream_status(request: Request) -> Response:
    """Twilio reports stream-started / stream-stopped / stream-error here (with an error code)."""
    from urllib.parse import parse_qsl
    form = dict(parse_qsl((await request.body()).decode(), keep_blank_values=True))
    log.warning("twilio stream status: %s", {k: v for k, v in form.items() if k.startswith("Stream") or k == "CallSid"})
    return Response(status_code=204)


@router.websocket("/telephony/stream")
async def telephony_stream(ws: WebSocket) -> None:
    await ws.accept()
    await TwilioCall(ws).run()


@router.websocket("/ws/callsim")
async def ws_callsim(ws: WebSocket) -> None:
    """Dashboard call simulator: the Flow 1 dialog with typed text + browser TTS. ?device=<id>&lang=hi"""
    await run_callsim(ws, ws.query_params.get("device") or None)
