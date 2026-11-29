"""WisprSTT against a local fake Wispr WebSocket server that follows the documented protocol."""
import asyncio
import base64
import json

import pytest
import websockets

from server.voice.wispr import PACKET_BYTES, FakeSTT, STTNotConfigured, WisprSTT


async def fake_wispr(ws):
    assert "api_key=Bearer%20k123" in ws.request.path
    auth = json.loads(await ws.recv())
    assert auth["type"] == "auth" and auth["language"] == ["hi", "en"]
    await ws.send(json.dumps({"status": "auth"}))
    positions = []
    while True:
        m = json.loads(await ws.recv())
        if m["type"] == "append":
            positions.append(m["position"])
            pk = base64.b64decode(m["audio_packets"]["packets"][0])
            assert pk[:4] == b"RIFF" and len(pk) == 44 + PACKET_BYTES  # constant 1 s packets
            await ws.send(json.dumps({"status": "text", "final": False, "position": m["position"],
                                      "body": {"text": "bijli", "detected_language": "hi"}}))
        elif m["type"] == "commit":
            assert m["total_packets"] == len(positions) and positions == list(range(len(positions)))
            await ws.send(json.dumps({"status": "info", "message": {"event": "commit_received"}}))
            await ws.send(json.dumps({"status": "text", "final": True, "position": 0,
                                      "body": {"text": "bijli ka bill", "detected_language": "hi"}}))
            return


def test_stream_protocol():
    async def go():
        async with websockets.serve(fake_wispr, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            stt = WisprSTT(api_key="k123", ws_url=f"ws://127.0.0.1:{port}")

            async def audio():
                for _ in range(5):  # 2.5 s of audio in odd-sized chunks -> 3 packets
                    yield b"\x01\x00" * 8000
            out = [r async for r in stt.stream(audio(), "hi")]
        assert out[-1].final and out[-1].text == "bijli ka bill" and out[-1].lang == "hi"
        assert sum(not r.final for r in out) == 3
    asyncio.run(go())


def test_no_key_raises_and_fake_works():
    with pytest.raises(STTNotConfigured):
        asyncio.run(WisprSTT(api_key="").transcribe(b""))
    assert asyncio.run(FakeSTT().transcribe("ruko".encode())).text == "ruko"
