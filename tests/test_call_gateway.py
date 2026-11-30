"""TwilioCall speech pacing, silence timer and barge-in, with a fake Twilio REST client (no network)."""
import asyncio
import time
from types import SimpleNamespace

from server.channels.phone_call.silence import SilenceTimer
from server.channels.phone_call.twilio_gateway import TwilioCall


class FakeREST:
    def __init__(self):
        self.updates = []

    async def update_call(self, sid, twiml):
        self.updates.append((time.monotonic(), twiml))
        return True


def make_call():
    c = TwilioCall(ws=None)
    c.rest, c.call_sid = FakeREST(), "CA1"
    return c


def test_lines_wait_for_previous_line_and_barge_in_skips_wait():
    async def go():
        c = make_call()
        await c.play("<Say>bill</Say>", 0.3)
        t0 = time.monotonic()
        await c.play("<Say>consent</Say>", 0.1)
        assert time.monotonic() - t0 >= 0.25  # waited for the bill line instead of cutting it off
        await c.play("<Say>long</Say>", 5)
        waiting = asyncio.create_task(c.play("<Say>next</Say>", 0.1))
        await asyncio.sleep(0.05)
        await c.play("<Pause/>", 0, interrupt=True)  # caller talks over the agent
        await asyncio.wait_for(waiting, 1)  # queued line no longer waits 5 s
        assert [u[1] for u in c.rest.updates][-2:] == ["<Pause/>", "<Say>next</Say>"]
        c.silence.cancel()
    asyncio.run(go())


def test_silence_reprompts_then_hangs_up():
    async def go():
        c = make_call()
        ev = []

        async def reprompt():
            ev.append("re")
            await c.play("<Say>are you there</Say>", 0)  # speaks through play(), like the real dialog

        c.dialog = SimpleNamespace(expecting_input=True, on_silence_reprompt=reprompt,
                                   on_silence_hangup=lambda: _append(ev, "bye"))
        c.silence = SilenceTimer(c._reprompt, c._hangup_silent, reprompt_sec=0.05, hangup_sec=0.15)
        c.silence.start()
        await asyncio.sleep(0.4)
        assert ev == ["re", "bye"]
    asyncio.run(go())


async def _append(ev, x):
    ev.append(x)


def test_no_barge_in_after_hangup():
    async def go():
        c = make_call()
        c.hung_up = True
        c.speaking_until = time.monotonic() + 5
        await c.barge_in()
        assert c.speaking_until > time.monotonic()  # goodbye keeps playing, hang-up stays
    asyncio.run(go())
