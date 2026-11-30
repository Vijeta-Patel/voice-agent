# Phone-call channel (Twilio)

Lets someone with a keypad phone call a number and get the same agent by voice (Flow 1: pay the electricity bill).

**Status: built and unit-tested, not yet live.** On our Twilio **trial** account, Twilio fetches our webhook but
only plays its own "test call" message and never runs app instructions, so a live call needs a paid account.
The **call simulator** (`/ws/callsim`) runs the exact same dialog with typed text instead of a phone line.

| File | What it does |
|---|---|
| `routes.py` | `POST /telephony/incoming` (TwiML), `WS /telephony/stream` (call audio), `POST /telephony/stream-status`, `WS /ws/callsim` |
| `twilio_gateway.py` | One live call: audio in → VAD → speech-to-text → dialog; speech out via call updates; barge-in; silence timer |
| `dialog.py` | The call conversation: greet → task → consumer number (read back in threes) → bill → consent → OTP → pay once → SMS |
| `callsim.py` | The same dialog over a WebSocket, for testing without Twilio |
| `audio.py`, `vad.py`, `tts.py`, `silence.py` | μ-law ↔ PCM16, voice activity detection, `<Say>` TwiML, re-prompt/hang-up timers |

It reuses the shared pieces like every other channel: `core/` (safety gate, Stop, events, device control),
`agent/` (NLU, bill skill), `speech/` (speech-to-text), `devices/` (Redroid pool), `notify/` (SMS).

To run it live: set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `PUBLIC_BASE_URL` (a tunnel to
port 3000) and a speech-to-text key, then point the number's voice webhook at `<PUBLIC_BASE_URL>/telephony/incoming`.
