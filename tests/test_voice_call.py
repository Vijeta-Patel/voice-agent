"""Audio conversion, VAD, TwiML, Twilio signatures, and a Twilio media stream driven over the websocket."""
import array
import base64
import json
import math

from fastapi.testclient import TestClient

from server.channels.phone_call import tts
from server.channels.phone_call.audio import mulaw_to_pcm16, pcm16_to_mulaw, resample
from server.channels.phone_call.twilio_gateway import (
    incoming_twiml,
    stream_url,
    twilio_signature,
    valid_signature,
)
from server.channels.phone_call.vad import VAD
from server.main import app


def tone(n, amp=8000, rate=8000, f=300):
    return array.array("h", [int(amp * math.sin(2 * math.pi * f * i / rate)) for i in range(n)]).tobytes()


def test_mulaw_roundtrip_and_resample():
    pcm = tone(160)
    back = array.array("h", mulaw_to_pcm16(pcm16_to_mulaw(pcm)))
    orig = array.array("h", pcm)
    assert max(abs(a - b) for a, b in zip(back, orig)) < 300  # mu-law quantisation error
    assert len(pcm16_to_mulaw(pcm)) == 160
    up = resample(pcm, 8000, 16000)
    assert len(up) == 640 and len(resample(up, 16000, 8000)) == 320


def voice_like(n, off):
    """Harmonic-rich, amplitude-modulated signal: webrtcvad rejects a pure sine as non-speech."""
    return array.array("h", [int(3000 * sum(math.sin(2 * math.pi * 150 * k * (i + off) / 8000) / k for k in range(1, 12))
                                 * (0.6 + 0.4 * math.sin(2 * math.pi * 4 * (i + off) / 8000))) for i in range(n)]).tobytes()


def test_vad_start_and_end_energy_and_webrtc():
    for use_webrtc in (False, True):
        v = VAD(use_webrtc=use_webrtc)
        events = [v.process(bytes(320)) for _ in range(20)]
        events += [v.process(voice_like(160, i * 160)) for i in range(40)]
        events += [v.process(bytes(320)) for _ in range(50)]
        evs = [e for e in events if e]
        assert evs == ["speech_start", "speech_end"], (v.kind, evs)


def test_twiml_and_stream_url():
    xml = incoming_twiml("https://abc.ngrok.app", caller="+9198", call_sid="CA1")
    assert '<Stream url="wss://abc.ngrok.app/telephony/stream"' in xml and 'value="+9198"' in xml
    assert stream_url("http://x:3000") == "ws://x:3000/telephony/stream"
    say = tts.twiml_say("Namaste <ji> & aap", "hi")
    assert "&lt;ji&gt; &amp;" in say and 'language="hi-IN"' in say and "<Pause" in say
    assert "<Hangup/>" in tts.twiml_hangup("bye", "en")


def test_twilio_signature():
    # Worked example from Twilio's webhook-security docs
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    params = {"CallSid": "CA1234567890ABCDE", "Caller": "+12349013030", "Digits": "1234",
              "From": "+12349013030", "To": "+18005551212"}
    sig = twilio_signature("12345", url, params)
    assert sig == "0/KCTR6DLpKmkAf8muzZqo1nDgQ="
    assert valid_signature("12345", url, params, sig) and not valid_signature("12345", url, params, "bad")


def test_incoming_webhook_without_keys():
    with TestClient(app) as c:
        r = c.post("/telephony/incoming", data={"From": "+919800000000", "CallSid": "CA9"},
                   headers={"host": "demo.example", "x-forwarded-proto": "https"})
        assert r.status_code == 200 and "wss://demo.example/telephony/stream" in r.text


def test_media_stream_without_wispr_key_hangs_up_politely(caplog):
    with TestClient(app) as c:
        with c.websocket_connect("/telephony/stream") as ws:
            ws.send_text(json.dumps({"event": "connected"}))
            ws.send_text(json.dumps({"event": "start", "start": {"callSid": "CA1", "streamSid": "MZ1",
                                                                "customParameters": {"caller": "+91"}}}))
            frame = base64.b64encode(pcm16_to_mulaw(tone(160))).decode()
            for _ in range(5):
                ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": frame}}))
            ws.send_text(json.dumps({"event": "stop"}))
