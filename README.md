# Voice agent that uses the phone for you

Built for **Scaler × Wispr Flow "Build for Bharat"**.

## Why

Our parents and grandparents can talk perfectly well, but phones keep changing, and even simple tasks become hard:
finding an app, paying a bill, ordering groceries. Every small thing means calling their children and waiting.

This agent does the task **on their own phone** while they watch. They say (or type) what they want; it opens the
app, taps and types for them, and says what it's doing. When the family lives apart, a son or daughter can help from
a **family dashboard** that shows the parent's phone live.

## Example

> **"Open Blinkit, add frozen peas and Malabar parotta, then go to checkout."**

The agent opens Blinkit, searches each item, checks the pack size, adds it to the cart and goes to checkout; every
step shows up on the dashboard with a screenshot. It **stops before paying**: the person pays on their own phone,
with their own PIN or fingerprint.

Two ways to use it:
- **On the phone itself:** open the chat page `/talk` in the phone's browser and speak (Wispr Flow keyboard) or type.
- **From far away:** the family dashboard at `/` shows the phone live; type a task, watch it happen, press **Stop**.

## What you need

- An **Android phone** with USB debugging, connected over USB (`adb`)
- **One LLM key** (`LLM_API_KEY`; Groq has a free tier). Nothing else is required.
- **Python 3.11+** or **Docker**

**Step by step: [SETUP.md](SETUP.md)** (about 5 minutes)

## Quick start (no phone, no keys)

```bash
git clone https://github.com/Vijeta-Patel/voice-agent.git && cd voice-agent
docker compose up --build
```
Open http://localhost:3000 to see the dashboard, then connect a phone and add a key with SETUP.md.

## Safety (plain code; the AI can't bypass it)

- Never pays by itself, and never types a PIN or password.
- A payment needs a clear "yes"; above ₹2000 (or when the amount is unknown) the family must also approve.
- **Stop** halts everything within about a second. One task per phone at a time.
- The app has no login: keep port 3000 on your own machine.

## Status

| | |
|---|---|
| Family dashboard + LLM planner on a real phone | Working (tested on an Android 16 phone) |
| Phone chat page with the Wispr Flow keyboard | Working |
| Phone calls for keypad phones (Twilio) | Built and tested on fakes; needs a paid Twilio account ([details](server/channels/phone_call/README.md)) |

## Code layout

```
server/
  main.py      builds the app and plugs in each channel's routes
  core/        shared: config, events + step log, safety gate, Stop, device control
  agent/       LLM planner, LLM providers, language understanding, skills
  speech/      speech-to-text (Wispr Flow, ElevenLabs fallback)
  devices/     ADB driver, device API, live screen stream
  channels/    dashboard · talk (phone chat) · mcp · phone_call
```

Tests: `pip install -r requirements.txt -r requirements-dev.txt && pytest -q` (no phone or keys needed).
