# Setup: control your Android phone

Goal: the dashboard at http://localhost:3000 shows your phone's live screen and runs tasks on it.
Tested on Linux with an Android 16 phone over USB. Each step says what you should see.

## 1. Get the code and a key
```bash
git clone https://github.com/Vijeta-Patel/voice-agent.git && cd voice-agent
cp .env.example .env
```
Put one LLM key in `.env` (`LLM_API_KEY=...`). Groq has a free tier: https://console.groq.com/keys

## 2. Prepare the phone
1. Settings → About phone → tap **Build number** 7 times.
2. Settings → Developer options → turn on **USB debugging** (and **Stay awake**).
3. Plug it in with a data cable, unlock it, tap **Allow** on "Allow USB debugging?".

## 3. Check adb sees it
```bash
adb devices        # install: sudo apt install adb   (or Android platform-tools)
```
Expect one line ending in `device`. `unauthorized` = accept the prompt on the phone.

## 4. Run the server (recommended: directly, Python 3.11+)
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn server.main:app --host 127.0.0.1 --port 3000
```
Expect `devices=1` in the startup log. Check: `curl localhost:3000/api/devices` lists your phone.

**Or with Docker:** start the host's adb server so the container can reach the phone, then compose:
```bash
adb kill-server && adb -a nodaemon server start &
echo "ADB_SERVER_HOST=host.docker.internal" >> .env
docker compose up --build
```

## 5. Use it
- **Dashboard (remote help):** open http://localhost:3000, click your phone in the sidebar, type in the chat:
  `open YouTube and play a bhajan`. Watch the live screen and step log. **Stop** halts it.
- **On the phone itself:** `adb reverse tcp:3000 tcp:3000`, then open `http://localhost:3000/talk` in the
  phone's Chrome and type or dictate (e.g. with the Wispr Flow keyboard).

## If something's off
| Symptom | Fix |
|---|---|
| No phone in the dashboard | `adb devices` must say `device`; restart the server after plugging in |
| Agent stuck, "could not read the screen" | Unlock the phone; close floating bubbles (e.g. Wispr's); Developer options → set the three animation scales to off |
| "LLM key not set" | Add `LLM_API_KEY` to `.env` and restart |
| `/talk` on the phone doesn't load | Re-run `adb reverse tcp:3000 tcp:3000` (it resets when the cable is replugged) |
