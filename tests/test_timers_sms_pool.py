import asyncio
from datetime import date

import pytest

from server.devices.redroid import NoFreeDevice, RedroidPool
from server.notify.sms import MockSMS, format_callback, format_receipt
from server.voice.silence import SilenceTimer


def test_silence_reprompt_then_hangup_and_reset():
    async def go():
        ev = []
        tm = SilenceTimer(lambda: ev.append("re"), lambda: ev.append("bye"), reprompt_sec=0.05, hangup_sec=0.1)
        tm.start()
        await asyncio.sleep(0.03)
        tm.reset()  # user spoke
        await asyncio.sleep(0.03)
        assert ev == []
        await asyncio.sleep(0.12)
        assert ev == ["re", "bye"] and not tm.running
    asyncio.run(go())


def test_sms_formats_and_mock_outbox():
    r = format_receipt(1240, "DEMO123", "hi", on=date(2026, 11, 30), payee="Demo Electricity Board")
    assert r == "Bhugtan safal: Rs 1,240 Demo Electricity Board, 30-11-2026. Ref: DEMO123. - Phone Sahayak"
    assert "Call again" in format_callback("en")
    m = MockSMS()
    asyncio.run(m.send("+910000000000", r))
    assert m.outbox[0]["text"] == r


def test_pool_without_hosts():
    with pytest.raises(NoFreeDevice):
        asyncio.run(RedroidPool([]).lease("s"))
