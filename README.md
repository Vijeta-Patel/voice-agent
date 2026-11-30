# Voice agent that uses the phone for you

A voice agent for **Scaler x Wispr Flow "Build for Bharat"**. You say what you want in Hindi, Hinglish or English, and it does it on an Android phone. It announces every step and asks before any money moves.

| Flow | What happens |
|---|---|
| **1. Keypad call** | Call a number, say your consumer number, and the agent pays the electricity bill on a cloud Android phone. You get an SMS receipt |
| **2. Voice page** `/talk` | Order groceries on Blinkit by voice and edit the cart by voice. Also finds and opens apps |
| **3. Family dashboard** `/` | See the parent's phone live, give it tasks, press Stop, approve large payments |

## Run

Needs Docker.

```bash
git clone https://github.com/Vijeta-Patel/voice-agent.git && cd voice-agent
docker compose up --build
```

Open <http://localhost:3000> to see the dashboard. No keys or phone are needed: try the **Call simulator** there (type `bijli ka bill bharna hai`).

## Optional keys

Run `cp .env.example .env`, fill in only what you have, then restart. `curl localhost:3000/api/config` shows what's on.

| Key | Turns on | Get it from |
|---|---|---|
| `WISPR_API_KEY` | Speech-to-text | Wispr / hackathon organisers (api-docs.wisprflow.ai) |
| `ELEVENLABS_API_KEY` | Speech-to-text fallback, used only when no Wispr key is set | elevenlabs.io → profile → API Keys |
| `LLM_API_KEY` | The LLM planner: any task in any app, from what's on screen (provider detected from the key) | Groq (free tier), Anthropic, OpenAI, OpenRouter or Gemini: the "API keys" page of each |
| `LLM_PROVIDER=claude-agent-sdk` (no key) | Same planner, using this machine's Claude Code login. Used for our demo video. Needs `pip install claude-agent-sdk` and the server run outside Docker | Claude Code installed and logged in |
| `TWILIO_*`, `PUBLIC_BASE_URL` | Real calls and SMS | console.twilio.com; a tunnel such as `cloudflared tunnel --url http://localhost:3000` for the URL (webhook: `/telephony/incoming`) |
| `REDROID_HOSTS` | Cloud Android for Flow 1 | `redroid-1:5555` after `docker compose --profile android up` (needs `sudo modprobe binder_linux devices="binder,hwbinder,vndbinder"`) |

Without an LLM key, simple requests ("open WhatsApp", "I can't find Instagram") still work through built-in rules.

## Status

| | |
|---|---|
| Dashboard controls a real phone (LLM planner, live screen, Stop) | Tested on an Android 16 phone over USB |
| Phone chat page `/talk`, typed or dictated with the Wispr Flow keyboard | Tested on the same phone |
| Phone calls over Twilio | Built and unit-tested. Our Twilio **trial** account plays only Twilio's own test message and never runs app instructions, so a live call needs a paid account |
| Wispr API mic button | Built; our Wispr API org was still awaiting verification |

## Connect a phone

1. On the phone, turn on **Developer options → USB debugging**. Plug it in and accept the prompt.
2. Check that `adb devices` lists it as `device`.
3. Run the server directly (simplest with a USB phone): `pip install -r requirements.txt && uvicorn server.main:app --port 3000`.
   With Docker instead, start the host's adb server and set `ADB_SERVER_HOST=host.docker.internal`.

The phone then shows up on the dashboard and on `/talk`. Any MCP client can also drive it at `/mcp/sse`.

## Safety (plain code; the AI can't bypass it)

- A payment needs a spoken "haan" to the stated amount.
- Above ₹2000, or when the amount is unknown, the family must also Approve.
- A payment is attempted only once.
- The agent never types a PIN or password.
- "Ruko" or Stop halts everything within about a second.

## How it works

```mermaid
flowchart LR
  Call[Keypad call] --> STT[Wispr STT] --> Brain
  Talk[Voice page] --> STT
  Dash[Dashboard / MCP] --> Brain
  Brain[NLU + skills + LLM planner] --> Gate[Safety gate] --> ADB[ADB] --> Phone[USB phone / Redroid]
  Brain --> SMS[SMS]
```

Code lives in `server/`: `voice/` (calls, Wispr, voice page), `brain/` (understanding, planner, skills, safety), `devices/` (ADB, Redroid), `dashboard/`, `mcp_server/`.

Tests: `pip install -r requirements.txt -r requirements-dev.txt && pytest -q`. They need no phone or keys.

The app has no login, so don't expose port 3000 publicly.
