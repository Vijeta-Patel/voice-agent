# Phone Sahayak: a voice agent that uses the phone for you

Built for **Scaler x Wispr Flow "Build for Bharat"**.

Millions of people in India can talk but struggle with smartphone apps: elderly parents, first-time users, and keypad-phone owners. Phone Sahayak lets them say what they want in Hindi, Hinglish or English. The agent then does it on a real Android phone, announcing every step and asking before any money moves.

| Flow | Who | What happens |
|---|---|---|
| **1. Keypad call** | Feature-phone user | Calls a number → speaks the consumer number → the agent pays the electricity bill on a cloud Android phone (Redroid) → SMS receipt |
| **2. Smartphone voice** | Elderly smartphone user | Speaks on the voice page `/talk` → the agent orders groceries on Blinkit, edits the cart by voice, finds lost apps |
| **3. Family dashboard** | Son/daughter far away | Sees the parent's phone live, types or dictates a task, presses Stop, approves large payments |

Speech-to-text is **Wispr Flow** only. Text-to-speech uses free built-in voices (browser, telephony).

## Quick start (5 minutes, no keys, no phone)

You need [Docker](https://docs.docker.com/get-docker/) with Docker Compose. Nothing else.

```bash
git clone https://github.com/Vijeta-Patel/voice-agent.git
cd voice-agent
docker compose up --build
```

The first build takes a few minutes. It's ready when the log shows `Uvicorn running on http://0.0.0.0:3000`.

| Open | What you'll see |
|---|---|
| <http://localhost:3000> | **Family dashboard.** Integration status (everything says "key not set"), device list, step log, Stop/Approve, SMS outbox |
| Dashboard → **Call simulator** | **Flow 1 without a phone line.** Type what a caller would say (e.g. `bijli ka bill bharna hai`, then a consumer number like `ek do teen chaar paanch chhah saat aath`). The agent replies in Hindi out loud and reads the number back in groups of three. With no cloud Android set up, it ends politely instead of paying |
| <http://localhost:3000/talk> | **Voice page (Flow 2).** Needs a connected phone (see below); without one it says "No phone connected" |
| <http://localhost:3000/demo/bill> | The **demo bill portal** the agent pays on (marked as a demo; no real provider, no money) |

Stop it with `Ctrl+C`, or `docker compose down`.

**Check it's healthy:** `curl localhost:3000/health` → `{"status":"ok"}`. `curl localhost:3000/api/config` shows which integrations are on.

### Unlock more, step by step

1. **Connect an Android phone** → the dashboard shows its screen live, and "WhatsApp kholo" works from the dashboard and `/talk`. No keys needed. See [Connect a real phone](#connect-a-real-phone-adb).
2. **Add a Wispr Flow key** → speak instead of typing on `/talk`.
3. **Add an LLM key** → multi-step tasks like "open YouTube and search bhajan".
4. **Add Redroid + Twilio** → real phone calls that pay the (demo) bill and send an SMS receipt.

To add keys: `cp .env.example .env`, fill in only the lines you have, then run `docker compose up --build` again.

## Optional keys (`.env`, copy from `.env.example`)

| Variable | Enables | Without it |
|---|---|---|
| `WISPR_API_KEY` | Speech-to-text on the voice page and phone calls | Type instead of speaking |
| `LLM_PROVIDER` (`anthropic`, `openai`, `groq`, `openrouter`, `gemini`), `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL` (any other OpenAI-compatible endpoint) | LLM planner for open-ended phone tasks; LLM fallback for understanding unclear requests. Anthropic defaults to `claude-opus-5-5` | Rule-based understanding; scripted skills (open/find app, Blinkit order, bill payment) still work; the dashboard says "LLM key not set" for other tasks |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `PUBLIC_BASE_URL` | Phone calls (Flow 1) and real SMS | SMS goes to the mock outbox on the dashboard |
| `REDROID_HOSTS` | Cloud Android phones for Flow 1 (e.g. `redroid-1:5555`) | Flow 1 has no device |
| `PAYMENT_APPROVAL_LIMIT` (default 2000) | Above this amount the family must press Approve | |
| `BILL_SITE_URL` | Where the Android device finds the demo bill portal | Defaults to `http://172.17.0.1:3000/demo/bill` |

Never commit `.env`. It is gitignored.

## Connect a real phone (ADB)

1. On the phone, go to **Settings → About phone** and tap **Build number** 7 times. Then open **Developer options** and turn on **USB debugging**.
2. Plug the phone into the computer and accept the "Allow USB debugging?" prompt on the phone.
3. On the host: `sudo apt install adb`, then `adb devices`. The phone should be listed as `device`.
4. **Running the server directly (simplest):** `pip install -r requirements.txt && uvicorn server.main:app --port 3000`.
   **Running in Docker:** start the host's adb server so the container can reach it (`adb kill-server && adb -a nodaemon server start &`), then set `ADB_SERVER_HOST=host.docker.internal` in `.env`.
5. `curl localhost:3000/api/devices` lists the phone. It now appears on the dashboard and the voice page.

Indic text can't be typed over ADB (`input text` is ASCII only). The agent says so instead of typing garbage.

## Cloud Android (Redroid) for Flow 1

```bash
sudo modprobe binder_linux devices="binder,hwbinder,vndbinder"   # once per boot
docker compose --profile android up
```

Then set `REDROID_HOSTS=redroid-1:5555`. Each call leases one instance, and it is reset (browser data cleared, home screen) after the call.

Flow 1 pays through a **demo bill portal** served by this app at `/demo/bill`. It is clearly marked as a demo, is not a real provider, and moves no money. That keeps the demo safe and repeatable.

## Dashboard (Flow 3)

At <http://localhost:3000>: pick a device, watch the screen live (~1 fps) with the current target highlighted, read the step log with screenshots, type or dictate a command (dictation with the Wispr Flow desktop app), press **Stop**, **Take over** (click the screenshot to tap, type box), and **Approve/Reject** payments above the limit. The mock SMS outbox and the integration status ("key not set") are shown there too.

Phone calls (Flow 1, needs Twilio keys and a public URL such as a tunnel): point the Twilio number's voice webhook at `PUBLIC_BASE_URL/telephony/incoming`.

## MCP server

Any MCP client (Claude Desktop, MCP Inspector) can drive the phone at `http://localhost:3000/mcp/sse`.
Tools: `list_devices`, `get_screen`, `tap`, `type`, `open_app`, `screenshot`, `scroll`, `back`, `home`.
Payment buttons and PIN/password fields are refused here too.

## Safety rules (plain code, the LLM cannot bypass them)

- Every action is announced before it happens and logged with a screenshot.
- Payments need a clear spoken "yes" to a question that stated the amount. Above `PAYMENT_APPROVAL_LIMIT`, the family must also press **Approve** on the dashboard.
- A payment is attempted **once**. It is never retried automatically.
- The agent **never types PINs or passwords**. At the UPI PIN screen it asks the user to type their PIN themselves.
- "Stop", "ruko", "band karo" (or the Stop button) halts everything within a second.
- Unclear speech is never acted on. The agent asks again.
- Known popups (update, rate us, ads, permissions) are dismissed once. Login or error screens stop the task and alert the family.

## Architecture

```mermaid
flowchart LR
  subgraph Users
    K[Keypad phone call]
    V[Voice page /talk]
    D[Family dashboard]
    M[MCP client]
  end
  K -- Twilio media stream --> GW[Voice gateway]
  V -- WebSocket audio/text --> TA[TalkAgent]
  GW --> STT[Wispr Flow STT]
  TA --> STT
  GW --> DLG[Dialog]
  TA --> NLU[NLU: rules + optional LLM]
  DLG --> NLU
  DLG --> PL[Planner / skills]
  TA --> SK[Skills: find_app, blinkit_order, electricity_bill]
  PL --> SAFE[Safety gate]
  SK --> SAFE
  SAFE --> DRV[AdbDriver]
  M --> SAFE
  DRV --> PH[USB phone]
  DRV --> RR[Redroid containers]
  D -- WebSocket --> BUS[EventBus]
  SK --> BUS
  PL --> BUS
  BUS --> D
  DLG --> SMS[SMS: Twilio / mock outbox]
```

| Path | What |
|---|---|
| `server/main.py` | FastAPI app, HTTP + WebSocket endpoints |
| `server/voice/` | Wispr client, voice page + `TalkAgent`, silence timer |
| `server/brain/nlu/` | Language detection, spoken numbers, yes/no/stop, intents (`RuleNLU`, `LLMNLU`) |
| `server/brain/` | Safety gate, session runtime (Stop), cart, unexpected screens, prompts in Hindi/English |
| `server/brain/skills/` | Scripted skills (no LLM needed) |
| `server/devices/` | `AdbDriver`, device registry, screen stream, Redroid pool |
| `server/mcp_server/` | MCP tools |
| `server/notify/` | SMS |
| `server/demo/` | Demo bill portal |

## Troubleshooting

| Problem | Fix |
|---|---|
| `port is already allocated` on 3000 | Something else uses port 3000. Stop it, or change the left side of `"3000:3000"` in `docker-compose.yml` |
| Phone not listed in the dashboard | `adb devices` must show it as `device` (not `unauthorized`: accept the prompt on the phone). In Docker, also set `ADB_SERVER_HOST=host.docker.internal` and start the host adb server as above |
| Mic button does nothing on `/talk` | Browsers only allow the mic on `localhost` or `https`. Open the page as `http://localhost:3000/talk` on the same computer, or put it behind https |
| "Wispr key not set" / "LLM key not set" | Expected without keys. Type instead, or add the key to `.env` and restart |
| Redroid won't start | Run the `modprobe binder_linux` line above first (Linux hosts only) |

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
```

The tests run against fake devices and a fake Wispr server, so no phone or keys are needed.
