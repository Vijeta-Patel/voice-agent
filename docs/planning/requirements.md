> Original build plan and progress log from the hackathon, kept for history. For what the project does now, see the [README](../../README.md) and [SETUP.md](../../SETUP.md).

# requirements.md: Voice Agent for Bharat (single source of truth)

**For any person or AI agent starting work on this repo:** read this whole file first. Everything below is **decided**. Do not narrow the scope, do not swap the stack, and do not re-ask these questions. If something here is truly impossible, stop and say why with evidence. Never quietly change the plan.

Hackathon: **Scaler x Wispr Flow "Build for Bharat", Round 2.** Build window 27–30 Nov. **Submission closes 30 Nov, 11:59 pm. One submission only.**

---

## 0. Locked decisions

| Topic | Decision |
|---|---|
| Team | **2 people, split equally, and both work on both areas.** Vijeta and the teammate each own part of "Phone & Device" and part of "Voice & Conversation". The teammate also owns the dashboard; **Vijeta does no dashboard work.** Exact owners in section 11. |
| Scope | **All three flows** (section 6). Not a single flow. |
| Device control | **Full control of an Android phone**: read screen, tap, type, scroll, open app, back, home, screenshot. An LLM planner decides the steps for any app. Scripted skills exist only as the no-key fallback. |
| Devices | **ADB only for Round 2 (decided 27 Nov).** Real Android phone over USB (or wireless debugging) **and Redroid containers**, both through `AdbDriver`. No companion app in the demo. |
| Speech-to-text | **Wispr Flow only** (sponsor). WebSocket streaming API: https://api-docs.wisprflow.ai/websocket_api (REST fallback exists). No other STT vendor. |
| Text-to-speech | Wispr has no TTS. Use **free built-ins only**: browser `speechSynthesis` (voice page + dashboard), Twilio voice `<Say>` (calls). |
| Telephony | **Twilio** (Media Streams). Exotel only if time is left. |
| LLM | Any tool-calling LLM behind an interface; key optional; never in the repo. |
| Backend | Python 3.11, FastAPI, Redis. |
| Android app | **Not in the Round 2 demo.** Source removed from the repo 29 Nov; recoverable from git history (commit 4e4d13a) for the finale. |
| Voice input for Flow 2 | **Voice page** (`GET /talk`): a browser page with a big mic button, large captions and browser TTS, opened on a laptop or tablet next to the phone. Audio → server → Wispr. |
| MCP | MCP server **on the backend**, forwarding to devices. Tools: `get_screen`, `tap`, `type`, `open_app`, `screenshot` (+ `scroll`, `back`, `home`). |
| Languages | Hindi, Marathi, Tamil, Telugu, Kannada, Bengali, English, code-mixed. Reply in the user's language. Demo minimum: Hindi + English. |

---

## 1. The product in one paragraph

A voice agent that **uses an Android phone on behalf of the user**. Keypad-phone users call a number. Older smartphone users press a big mic button. Their children control the parent's phone from a web dashboard. The agent understands the request in the user's language, asks for any missing details one question at a time, operates the apps step by step (announcing each action and checking the result), reads results back, and **never pays without an explicit spoken "yes"**. Payments above a limit also need a family member's approval. "Stop" halts everything instantly.

---

## 2. Hackathon submission rules (breaking any of these = out)

Judges run:
```bash
git clone <repo> && cd voice-agent
docker compose up                # no .env file, no keys
# open http://localhost:3000     # must show OUR dashboard
```

| # | Organiser rule | How we comply |
|---|---|---|
| R1 | Public GitHub repo | Repo public; no secrets anywhere, including git history. |
| R2 | `docker-compose.yml`, one command starts the app | `docker compose up`, nothing else. |
| R3 | Port in compose (e.g. `3000:3000`) shows the app, not a default page | `app` maps `3000:3000`; `GET /` serves the dashboard. |
| R4 | Starts and shows the main screen **without secret keys**; features needing a key may show "key not set" | No key read at import/startup; each integration shows "key not set" when off. |
| R5 | `.env.example` with placeholders; app starts **without** `.env` | Every setting has a code default; compose doesn't require `.env`. |
| R6 | About 300+ lines of own code; template with small changes fails | Real code throughout. |
| D1 | Demo video, YouTube public/unlisted, **≤ 3:00**, product working | Section 13. |
| D2 | Pitch deck **PDF, key points as text**: problem & solution; who/how many; dependencies & what if costly/down; launch plan | Section 14. |
| D3 | Live link (optional bonus) | Our host, keys only on the server. |

Codebase rules that protect R1–R5:
- Default compose services are **`app` + `redis` only**. **Redroid sits behind `profiles: ["android"]`**, because it needs host kernel module `binder_linux`.
- No mandatory `env_file`. Use `environment:` with defaults, or `env_file: [{path: .env, required: false}]`.
- The Docker build must **not** need the Android SDK, a GPU or private network resources.
- `requirements.txt` pinned; prebuilt-wheel packages only; base `python:3.11-slim`.
- `.gitignore` has `.env` from the first commit.

---

## 3. Architecture

```
KEYPAD PHONE --call--> Twilio --Media Stream WS (8kHz mulaw)--+
                                                              |
VOICE PAGE /talk (browser beside the phone) --WS (audio/text)-+--> FastAPI SERVER (port 3000)
                                                              |     - Voice gateway: VAD, Wispr STT, TTS routing, barge-in
FAMILY DASHBOARD (browser) --WS (events, commands)------------+     - Agent brain: NLU, dialog, LLM planner, skills
                                                                    - SAFETY GATE (plain code)
                                                                    - Session store (Redis / memory)
                                                                    - Device layer: AdbDriver (USB phone + Redroid)
                                                                    - MCP server -> Device layer
                                                                    - SMS (Twilio / mock outbox)
```

---

## 4. Components

| ID | Component | Owner |
|---|---|---|
| C1a | Voice: Wispr STT client (used by calls, app mic, dashboard) | Vijeta |
| C1b | Voice: Twilio stream, audio convert, VAD, TTS routing (`speak`), barge-in, silence timers | Teammate |
| C2a | Conversation: NLU (rules + LLM), number/language/yes-no/stop helpers, prompts `t()`, clarify, cart edits | Vijeta |
| C2b | Conversation: dialog state machine, session store, EventBus, step log | Teammate |
| C2c | Agent actions: scripted skills (`electricity_bill`, `blinkit_order`, `find_app`) | Vijeta |
| C2d | Agent actions: LLM planner, `run_steps`, unexpected-screen handling | Teammate |
| C3 | Safety gate: consent, family approval, single payment, stop | Vijeta |
| C5a | Device: device registry, screen stream | Vijeta |
| C5b | Device: AdbDriver, UI-tree parser + `find_element`, Redroid pool | Teammate |
| C6 | MCP server | Vijeta |
| C7 | Notifications: Twilio SMS + mock outbox | Teammate |
| C8 | Voice page `/talk` (Flow 2 mic, captions, TTS). The companion Android app is deferred. | Vijeta |
| C9 | Family dashboard (web) | Teammate |
| C10 | Packaging: compose + Dockerfile + M0 skeleton | Teammate |
| C11 | README, pitch deck | Vijeta |

---

## 5. Repo layout

```
voice-agent/
  requirements.md  README.md  docker-compose.yml  Dockerfile  .env.example  .gitignore  requirements.txt
  server/
    main.py  config.py  models.py  events.py
    voice/   twilio_gateway.py  app_voice.py  audio.py  vad.py  wispr.py  tts.py  timers.py
    brain/   dialog.py  planner.py  prompts.py  safety.py
             nlu/ rules.py  llm.py  numbers.py  lang.py
             skills/ base.py  electricity_bill.py  blinkit_order.py  find_app.py
    session/ base.py  memory.py  redis_store.py
    devices/ base.py  ui_tree.py  adb_driver.py  redroid_pool.py  app_driver.py  registry.py
    mcp_server.py
    notify/  base.py  mock.py  twilio_sms.py
    dashboard/ index.html  app.js  style.css
  tests/
```

---

## 6. The three flows (step-by-step, with the functions each step uses)

### Flow 1: Keypad phone pays the electricity bill (Twilio + Redroid)
1. User calls the Twilio number → `POST /telephony/incoming` returns TwiML `<Connect><Stream>` → `WS /telephony/stream`.
2. Greet in Hindi (`t("greet","hi")`, `speak`). First reply → `wispr.stream` → `detect_language` → session language set.
3. `nlu.parse` → intent `pay_bill`. If unclear: `clarify` (one question, two options).
4. Ask for the consumer number → `normalize_spoken_number` → read back with `group_digits_for_speech` → `classify_yes_no`. On a no: collect in short chunks.
5. `redroid_pool.lease(sid)` → announce → `planner.run` (or `skills.electricity_bill` with no LLM) opens the bill app/site, enters the number, reads provider, amount, due date. Each step verified.
6. Speak provider, `amount_to_speech`, due date → `safety.require_spoken_consent`. Above the limit → `safety.wait_family_approval` (dashboard).
7. Ask for the OTP → `normalize_spoken_number` → `type` → `safety.guard_single_payment` → pay once.
8. Read the reference ID → speak confirmation → `sms.send(format_receipt(...))` → `redroid_pool.release(sid)` (reset).

### Flow 2: Smartphone user orders groceries + navigation help (ADB + voice page)
1. Big mic button on the voice page `/talk` (laptop/tablet beside the phone) → audio to `WS /ws/talk/{device_id}` → `wispr.stream` → text.
2. `nlu.parse` → intent `order_groceries`, items `[milk, bread]`, provider `Blinkit`.
3. `AdbDriver.open_app("Blinkit")` on the USB phone → for each item: search, pick the top result, add to cart (planner or `skills.blinkit_order`).
4. Show the cart in large captions on the voice page and read the items + total aloud (browser TTS on the voice page).
5. Voice edits ("do doodh kar do", i.e. "make it two milks"; "bread hata do", i.e. "remove the bread") → update → read again.
6. Spoken yes (`require_spoken_consent`) → pay via the default UPI app. **The user types their own UPI PIN. The agent never types PINs or passwords.**
7. Announce order + delivery time.
8. Navigation: "WhatsApp nahi mil raha" ("I can't find WhatsApp") → `skills.find_app` → open it → its home-screen position is highlighted on the dashboard screenshot (ADB can't draw on the phone).

### Flow 3: Child controls parent's phone from the dashboard
1. Dashboard → device list (`GET /api/devices`) → select the parent's phone.
2. Live screen at 1 fps + step log (`WS /ws/dashboard/{device_id}`).
3. Child types or dictates (Wispr) an instruction → `planner.run(goal, device)`.
4. Each step: announce → highlight → act → verify → `log_step` with screenshot → shown live.
5. **Stop** → `safety.cancel_all` immediately. **Take over** → agent paused; a click on the screenshot = `tap(x,y)`; a text box = `type`.
6. Any payment still needs the parent's spoken yes (or the child's Approve above the limit).

---

## 7. Contracts (agree before splitting work; change only together)

### 7.1 DeviceDriver (Python)
```python
class DeviceDriver(Protocol):
    device_id: str
    async def get_screen(self) -> Screen
    async def screenshot(self) -> bytes                      # PNG
    async def tap(self, target: str | tuple[int, int]) -> None   # element id or (x, y)
    async def type(self, text: str, target: str | None = None) -> None
    async def scroll(self, direction: Literal["up","down","left","right"]) -> None
    async def open_app(self, name_or_package: str) -> None
    async def back(self) -> None
    async def home(self) -> None
    async def highlight(self, bounds: tuple[int,int,int,int]) -> None
```

### 7.2 Screen JSON (same for ADB and the app)
```json
{"package":"com.grofers.customerapp","activity":"...","width":1080,"height":2400,
 "elements":[{"id":"n17","text":"Search","desc":"","cls":"EditText","bounds":[40,200,1040,320],
              "clickable":true,"editable":true,"scrollable":false}]}
```

### 7.3 Server ↔ companion app WebSocket (`/ws/device`): DEFERRED, not used in Round 2
```jsonc
// app -> server
{"type":"hello","device_id":"...","pair_token":"...","model":"...","android":14}
{"type":"voice_text","text":"doodh aur bread","lang":"hi","final":true}   // if the app calls Wispr itself
{"type":"audio","pcm16_b64":"...","rate":16000}                          // if the server calls Wispr
{"id":"c1","ok":true,"screen":{...}}  {"id":"c2","ok":true}  {"id":"c3","ok":false,"error":"..."}
{"id":"c5","ok":true,"png_b64":"..."}
// server -> app
{"id":"c1","cmd":"get_screen"} {"id":"c2","cmd":"tap","target":"n17"} {"id":"c2b","cmd":"tap","x":540,"y":1200}
{"id":"c3","cmd":"type","text":"milk","target":"n17"} {"id":"c4","cmd":"open_app","name":"Blinkit"}
{"id":"c5","cmd":"screenshot"} {"id":"c6","cmd":"scroll","direction":"down"} {"id":"c7","cmd":"back"} {"id":"c8","cmd":"home"}
{"id":"c9","cmd":"highlight","bounds":[0,0,100,100]} {"id":"c10","cmd":"caption","text":"..."}
{"id":"c11","cmd":"speak","text":"...","lang":"hi-IN"} {"id":"c12","cmd":"stop_speaking"}
```

### 7.4 Dashboard WebSocket (`/ws/dashboard/{device_id}`)
```jsonc
// server -> dashboard
{"type":"screen","png_b64":"...","highlight":[x1,y1,x2,y2]}
{"type":"step","ts":"ISO8601","say":"Blinkit khol raha hoon","action":"open_app Blinkit","result":"ok","png_b64":"..."}
{"type":"state","state":"CONFIRM_PAYMENT"}  {"type":"approval_needed","amount":2400,"payee":"..."}
{"type":"transcript","who":"user|agent","text":"...","lang":"hi"}
// dashboard -> server
{"type":"command","text":"WhatsApp kholo"} {"type":"stop"} {"type":"takeover","on":true}
{"type":"tap","x":540,"y":1200} {"type":"type","text":"..."} {"type":"approve"} {"type":"reject"}
```

### 7.5 HTTP endpoints
| Method/path | Purpose |
|---|---|
| `GET /` | Dashboard |
| `GET /health` | `{"status":"ok"}` |
| `GET /api/config` | `{"wispr":bool,"llm":bool,"twilio":bool,"redis":bool,"redroid":int,"devices":int}` |
| `GET /api/devices` | Connected phones + Redroid instances |
| `POST /api/pair` | Create a pairing code for a phone |
| `POST /telephony/incoming` | Twilio voice webhook |
| `WS /telephony/stream` | Twilio media stream |
| `WS /ws/device` | Companion app |
| `WS /ws/dashboard/{device_id}` | Dashboard |
| `/mcp` | MCP server (streamable HTTP) |

---

## 8. Function list

Sizes: S is under 1 hour, M is 1–3 hours, L is over 3 hours. **[R]** marks functions reused across flows; build them first. Each function is done when its test passes (section 10).

### 8.1 Shared [R] (Vijeta: number, language, yes/no, stop helpers, `t()`. Teammate: EventBus, `log_step`, SessionStore, `parse_ui_tree`, `find_element`)
| Function | Behaviour |
|---|---|
| `normalize_spoken_number(text, lang) -> str` (M) | "double five" → "55", "triple zero" → "000", Hindi/Marathi/Tamil/Telugu/Kannada/Bengali number words → digits, removes filler and spaces |
| `group_digits_for_speech(digits, size=3) -> str` (S) | "123456789" → "1 2 3, 4 5 6, 7 8 9" |
| `amount_to_speech(amount, lang) -> str` (S) | 1240 → "ek hazaar do sau chaalis rupaye" / "one thousand two hundred forty rupees" |
| `detect_language(text) -> str` (S) | Script + keywords; Hinglish → "hi" |
| `classify_yes_no(text, lang) -> "yes"\|"no"\|"unclear"` (S) | haan/ji/theek hai/yes vs nahi/mat/no |
| `is_stop_command(text) -> bool` (S) | stop/ruko/band karo/cancel/bas/niruthu/aagu |
| `t(key, lang, **vars) -> str` (M) | All spoken lines, short sentences, per language |
| `EventBus.publish(channel, event)` / `subscribe(channel)` (S) | Fan-out to dashboard, app, logs |
| `log_step(sid, say, action, result, png)` (S) | Timestamped log + screenshot; published to the dashboard |
| `SessionStore.get/save/update/delete` (S) | Redis or memory |
| `parse_ui_tree(raw, source) -> Screen` (M) | uiautomator XML or app JSON → Screen (7.2) |
| `find_element(screen, query) -> Element\|None` (M) | Match by text/desc/id, case-insensitive, fuzzy, multilingual |

### 8.2 Voice gateway (Vijeta: `WisprSTT.stream`. Teammate: Twilio, audio convert, VAD, `speak`, barge-in, silence timers)
| Function | Behaviour |
|---|---|
| `twilio_incoming()` (S) | TwiML opening the media stream |
| `twilio_stream(ws)` (M) | Decode frames, feed VAD + Wispr, send audio out, handle `stop`/`mark` events |
| `mulaw_to_pcm16`, `pcm16_to_mulaw`, `resample(pcm, from, to)` (S) | Audio conversion to Wispr's format |
| `VAD.process(frame) -> "speech_start"\|"speech_end"\|None` (M) | webrtcvad |
| `WisprSTT.stream(audio_iter, lang_hint)` [R] (M) | Wispr WebSocket client → partial/final text (+ confidence if Wispr provides it) |
| `speak(sid, text, lang)` (M) | Routes TTS: Twilio `<Say>` / app `speak` / dashboard speechSynthesis |
| `barge_in(sid)` (S) | Twilio `clear` message / app `stop_speaking` |
| `SilenceTimer.start/reset/cancel` (M) | Re-prompt at 6 s, end at 20 s + callback SMS |

### 8.3 Brain (Vijeta: NLU, clarify, Cart, skills. Teammate: Dialog, Planner, run_steps, handle_unexpected_screen)
| Function | Behaviour |
|---|---|
| `NLU.parse(text, lang, state) -> {intent, slots, confidence}` (M) | Intents: `pay_bill`, `order_groceries`, `find_app`, `open_app`, `device_task`, `help`, `stop`. Slots: provider, consumer_no, items[{name,qty}], app |
| `RuleNLU` (M) / `LLMNLU` (M) | Rules always available; LLM when a key is set; LLM error → rules |
| `clarify(options, lang)` (S) | One question, two options |
| `Dialog.on_utterance(sid, text, conf)` (L) | Order: stop check → confidence check → state dispatch → reply |
| `Dialog.on_low_confidence(session)` (S) | Ask again; after 2 failures, `yes_no_mode` |
| `Dialog.ask_next_slot(session)` (S) | One question at a time |
| `Planner.run(goal, device, sid, max_steps=25)` (L) | Loop: `get_screen` → LLM picks a tool (`tap`,`type`,`scroll`,`open_app`,`back`,`home`,`ask_user`,`request_payment`,`done`,`fail`) → `say` → `highlight` → act → `get_screen` verify → `log_step` |
| `Step(say, action, expect)` + `run_steps(steps, device, sid)` [R] (M) | Scripted path, same announce/verify/log behaviour |
| `skills.electricity_bill` (M), `skills.blinkit_order` (M), `skills.find_app` (S) | No-LLM fallback scripts |
| `handle_unexpected_screen(screen)` (M) | Dismiss known popups (update, rate, permission, ads) **once**; login/error/unknown → stop, explain simply, escalate to dashboard |
| `Cart.read_back()`, `Cart.apply_edit(text)` (M) | Flow 2 cart edits by voice |

### 8.4 Safety gate (Vijeta). Plain code; the LLM can never bypass it.
| Function | Behaviour |
|---|---|
| `require_spoken_consent(session, amount, payee) -> bool` | True only if the latest utterance is a clear "yes" to a prompt that stated this amount |
| `needs_family_approval(amount)` / `wait_family_approval(sid, timeout)` | Above `PAYMENT_APPROVAL_LIMIT` → dashboard Approve required |
| `guard_single_payment(session)` | Raises if a payment was already attempted; never auto-retry |
| `is_payment_action(screen, target) -> bool` | Detects Pay/Confirm/Place order/UPI buttons; the planner's tap on these goes through the gate |
| `forbid_secret_entry(screen, target)` | Refuses typing into password/PIN fields |
| `cancel_all(sid)` | Cancel task + timers + TTS, release device, publish `cancelled` |

### 8.5 Device layer (Vijeta: DeviceRegistry, screen_stream, RedroidPool. Teammate: AdbDriver)
| Function | Behaviour |
|---|---|
| `AdbDriver` (all 7.1 methods) (M) | `uiautomator dump /dev/tty`, `input tap/text/swipe/keyevent`, `screencap -p`, `monkey -p <pkg> 1` |
| `RedroidPool.lease(sid)` / `release(sid)` / `reset(device)` (M) | One container per task; reset with `pm clear` on used apps or a container restart |
| *(Deferred)* `AppDriver` (all 7.1 methods) (M) | JSON commands over `/ws/device`, awaits the reply by `id`, 10 s timeout |
| `DeviceRegistry.register/pair/list/get/remove` (S) | Pairing code → device_id |
| `screen_stream(device_id, fps=1)` (S) | Pushes screenshots to dashboard subscribers |

### 8.6 MCP server (Vijeta)
| Tool | Maps to |
|---|---|
| `list_devices()` | `DeviceRegistry.list` |
| `get_screen(device_id)` | `get_screen` |
| `tap(device_id, target_or_xy)` | `tap` (through the safety gate) |
| `type(device_id, text, target?)` | `type` (through `forbid_secret_entry`) |
| `open_app(device_id, name)` | `open_app` |
| `screenshot(device_id)` | `screenshot` |
| `scroll` / `back` / `home` | same |

### 8.7 Notifications (Teammate)
`SMS.send(to, text)` [R] (mock outbox shown on the dashboard / Twilio), `format_receipt(amount, date, ref, lang)`, `format_callback(lang)`.

### 8.8 Companion Android app: DEFERRED (not in Round 2; ADB only)

Round 2 replacement, owner Vijeta: **voice page** `GET /talk` + `WS /ws/talk/{device_id}`: device picker, big mic button (MediaRecorder → server → Wispr), typed fallback, large captions of what the agent says, browser `speechSynthesis` in the user's language, Stop button. (M, ~3 h)

The table below is kept for the finale:
| Class/function | Behaviour |
|---|---|
| `AgentAccessibilityService` | Connects, keeps the root window, receives events |
| `ScreenReader.dump(): JSONObject` | Walks `rootInActiveWindow` → Screen JSON (7.2) |
| `CommandExecutor.tap(id or x,y)` | `performAction(ACTION_CLICK)` or `dispatchGesture` |
| `CommandExecutor.type(text, id)` | `ACTION_SET_TEXT` |
| `CommandExecutor.scroll/back/home/openApp` | `ACTION_SCROLL_*`, `performGlobalAction`, launch intent via `PackageManager` |
| `Screenshotter.capture()` | `takeScreenshot` (API 30+); fallback MediaProjection |
| `Overlay.highlight(bounds)`, `Overlay.caption(text)` | `TYPE_ACCESSIBILITY_OVERLAY`, large text |
| `Speaker.speak(text, lang)`, `stop()` | Android `TextToSpeech` |
| `MicActivity` | Big mic button → audio → Wispr (direct or via server) |
| `ServerSocket` | OkHttp WS, auto-reconnect, `hello` with the pairing token, dispatches commands, replies by `id` |
| `PairingActivity` | Server URL + pairing code |

### 8.9 Dashboard (Teammate)
Device list and select · live screen (1 fps) with highlight box · step log (time, said, action, result, thumbnail) · transcript · command box + Wispr dictation · **Stop** · **Take over** (click-to-tap, type box) · Approve/Reject banner · integration status panel ("key not set") · mock SMS outbox · pairing code button.

---

## 9. Behaviour rules (all flows)
- Short sentences. One question at a time. **Announce every action before doing it.**
- Read numbers slowly in groups of three; confirm with yes/no.
- Low transcription confidence or noise: **never act on a guess**. Ask again; after 2 failures, use yes/no questions only.
- Silence: re-prompt at 6 s; end politely at 20 s; send a callback SMS (calls).
- Unexpected screen: dismiss known popups once; otherwise stop, explain, escalate to the dashboard.
- **Payments: explicit spoken yes; above the limit also family Approve; never auto-retry; never type PINs/passwords.**
- "Stop" / "cancel" / "ruko" at any time: halt everything immediately.
- Log every action with timestamp, screenshot, result.
- Always reply in the user's detected language.

---

## 10. Milestones and acceptance criteria (how we know it's done)

Each milestone is done only when **every** check passes, run for real. A clean build doesn't count. Record the result (pass/fail + note) in `PROGRESS.md`.

### M0: Skeleton (day 1, before any feature work)
- [ ] `docker compose up` on a fresh clone with **no `.env`** → `app` + `redis` start, no stack traces in logs.
- [ ] `curl localhost:3000/health` → `{"status":"ok"}`.
- [ ] `curl localhost:3000/api/config` → all integrations `false`, `devices: 0`.
- [ ] `http://localhost:3000` shows the dashboard with the status panel saying "key not set" for Wispr, LLM, Twilio.
- [ ] `.env.example`, `.gitignore` (with `.env`), pinned `requirements.txt` exist.
- [ ] Contracts in section 7 exist as code (`models.py`, `devices/base.py`) with fakes (`FakeDriver`).
- [ ] `pytest` runs (even if few tests).

### M1: Device control works
- [ ] **ADB:** with a phone on USB or Redroid running, `AdbDriver` returns a Screen with ≥ 1 element, taps by element id, types text, opens an app by name, returns a PNG.
- [ ] **ADB phone:** with the phone on USB debugging, `GET /api/devices` lists it, and `/api/devices/<serial>/screen` + `/screenshot` work; tap/type/open_app work on it.
- [ ] Dashboard shows the phone screen live at ~1 fps.
- [ ] MCP: an MCP client (e.g. MCP Inspector) lists the tools and `get_screen` / `tap` work on the phone.
- [ ] Unit tests pass: `normalize_spoken_number` ("double five" → 55, "teen char saat" → 347, "ek sau bees" → 120), `group_digits_for_speech`, `classify_yes_no`, `is_stop_command`, `parse_ui_tree` on a saved XML fixture.

### M2: Flow 3 (dashboard controls the phone) end to end. Passes with AdbDriver on a USB phone; the companion app is not required
- [ ] Typed "open WhatsApp" → the agent opens WhatsApp on the real phone; each step appears in the log with a screenshot.
- [ ] A multi-step command (e.g. "open YouTube and search bhajan") completes via the planner (LLM key set).
- [ ] **Stop** pressed mid-task halts within 1 s; no further taps.
- [ ] *(Optional, after M4)* **Take over:** clicking the live screen taps the phone at that point.
- [ ] Dictating with the Wispr Flow desktop app into the command box runs the command (no code needed).
- [ ] With no LLM key: the dashboard says "LLM key not set". `find_app`/`open_app` intents still work through rules.

### M3: Flow 2 (smartphone voice) end to end
- [ ] Voice page mic → "Blinkit se doodh aur bread mangao" ("order milk and bread from Blinkit") → Blinkit opens, both items are in the cart.
- [ ] Cart shown in large captions and read aloud in Hindi by the voice page.
- [ ] "Bread hata do" ("remove the bread") → bread removed, cart read again.
- [ ] The agent does **not** tap Place order/Pay until a spoken "haan" (yes); "nahi" (no) → no payment.
- [ ] The UPI PIN screen: the agent stops and tells the user to enter the PIN themselves.
- [ ] "WhatsApp nahi mil raha" ("I can't find WhatsApp") → WhatsApp opens and its position is highlighted on the dashboard.
- [ ] Saying "ruko" (stop) during any step halts it.
- [ ] A low-confidence or garbled utterance → the agent asks again and takes no action.

### M4: Flow 1 (keypad call) end to end
- [ ] Calling the Twilio number from any phone → greeting in Hindi.
- [ ] A spoken consumer number is read back in groups of three; "nahi" → re-collected in chunks.
- [ ] Redroid leased → bill fetched → provider, amount and due date spoken.
- [ ] "Haan" → OTP asked → entered → paid **once**; SMS receipt with amount, date and reference ID received.
- [ ] An amount above `PAYMENT_APPROVAL_LIMIT` → dashboard shows Approve; nothing is paid until it's pressed.
- [ ] Talking over the agent stops its speech immediately (barge-in).
- [ ] Silence → re-prompt at 6 s, hang up at 20 s, callback SMS sent.
- [ ] Container released and reset after the call.

### M5: Ship (30 Nov)
- [ ] Everything in M0 re-checked on a **fresh clone on another machine** by the person who did NOT write the compose file.
- [ ] Secrets scan: `git log -p | grep -iE "api[_-]?key|token|secret|auth_token|sid"` shows nothing real.
- [ ] Repo public; README has: what it is, `docker compose up`, the optional keys table, how to connect a phone over ADB (USB debugging), how to enable Redroid (`docker compose --profile android up`), architecture diagram.
- [ ] Video ≤ 3:00 uploaded (public/unlisted).
- [ ] Deck PDF done (text, 4 required points).
- [ ] Theme selected; Round 2 FAQs read; submitted well before 11:59 pm.

**Optional from the start (build only after M4 passes):** Take over; `LLMNLU` (rules are enough for the demo; the LLM planner is still core); languages beyond Hindi + English; Redroid `reset` (restart the container instead); Exotel; more than one Redroid instance. These are not in any phase's exit check.

**If a phase slips:** never skip M5. Drop optional items first, then cut M4 (Flow 1) before M3, and M3 before M2. **Never cut:** the safety gate, no-keys startup, Stop.

---

## 11. Team split (2 people)

**Both people work on both areas.** Each owns part of "Phone & Device" and part of "Voice & Conversation". The teammate also owns the dashboard; **Vijeta does no dashboard work.** Round 2 is **ADB only**: no companion app (decided 27 Nov).

**Already done in Phase 0–1 (27 Nov, see `PROGRESS.md`):** M0 skeleton, contracts, AdbDriver (unit-tested; needs a real-phone check), `parse_ui_tree` + `find_element`, EventBus + `log_step`, SessionStore, number/language/yes-no/stop helpers, `t()` prompts, the pay-button and PIN-field checks.

| Area | Vijeta | Teammate |
|---|---|---|
| **Phone & Device** | AdbDriver real-phone check; DeviceRegistry + screen stream; Redroid pool; MCP server; scripted skills (`electricity_bill`, `blinkit_order`, `find_app`); `handle_unexpected_screen` | LLM `Planner.run`; `run_steps` |
| **Voice & Conversation** | Wispr client (`WisprSTT.stream`); `RuleNLU` + `clarify` (`LLMNLU` optional); cart read-back + voice edits; rest of the safety gate (`cancel_all`, `wait_family_approval`); **voice page `/talk`** (Flow 2 mic, captions, browser TTS); silence timers; SMS | Twilio gateway (incoming, stream, audio convert, VAD); `speak` routing; barge-in; Dialog state machine |
| **Dashboard & packaging** | — | Dashboard (all of 8.9); keeps compose/Dockerfile working |
| **Shipping** | README, pitch deck | Fresh-clone test, secrets scan, video edit |

**Remaining load** (S = 0.5 h, M = 2 h, L = 4 h from section 8; estimates, not measurements):

| | Vijeta | Teammate |
|---|---|---|
| Phone & Device | ADB check ~1 h · registry/stream ~1 h · Redroid ~2 h · MCP ~2 h · skills ~4.5 h · popups ~2 h → **~12.5 h** | planner + run_steps ~6 h → **~6 h** |
| Voice & Conversation | Wispr ~2 h · RuleNLU + clarify ~2.5 h · cart ~2 h · safety rest ~1.5 h · voice page ~3 h · silence ~2 h · SMS ~1 h → **~14 h** | Twilio + audio + VAD + speak + barge-in ~7.5 h · Dialog ~5 h → **~12.5 h** |
| Dashboard | — | **~10 h** |
| **Total** | **~26.5 h + deck + README** | **~28.5 h + video + fresh-clone test** |

**Hand-offs between the two** (signatures already in code):
- Teammate's `run_steps` / `Step` → used by Vijeta's skills.
- Teammate's `Planner.run` → calls Vijeta's safety gate (`is_payment_action`, `require_spoken_consent`, `forbid_secret_entry`) before risky taps, and Vijeta's `handle_unexpected_screen` when a step fails.
- Teammate's Dialog → calls Vijeta's `NLU.parse`, helpers, `t()`, `WisprSTT.stream`, silence timers.
- Vijeta's voice page and teammate's dashboard both talk to the server over WebSocket only; both read events from the EventBus.

### Phases

| Phase | When | Vijeta | Teammate | Exit check (both must pass) |
|---|---|---|---|---|
| **0. Contracts + risk checks** | 27 Nov | Done: contracts done. **Risk checks (16a): Wispr API access + audio format** | Done: contracts done. **Risk checks (16a): Redroid on this machine, Twilio trial with Indian numbers** | All 16a checks have a recorded pass/fail and a fallback decision |
| **1. Foundations** | 27 Nov | Done: helpers + `t()`. **Left:** `sudo apt install adb`, phone on USB debugging, AdbDriver real-phone check. In Docker the container reaches the phone through the host's adb server: run `adb start-server` on the host (`adb -a nodaemon server` to listen beyond localhost) and set `ADB_SERVER_HOST=host.docker.internal`, or run the server outside Docker for development | Done: M0, AdbDriver (unit-tested), `parse_ui_tree`, EventBus | **AdbDriver returns a real Screen from the USB phone** (M0 + helper tests already pass) |
| **2. Device control + Flow 3** | 28 Nov | `RuleNLU` + `clarify`; rest of the safety gate; Wispr client; registry + screen stream; MCP server | `Planner.run` + `run_steps`; dashboard: device list, live screen, step log, command box, Stop, Approve banner, status panel. (Dictation = Wispr Flow desktop app, no code.) | **M1 + M2**: the dashboard drives the USB phone through the planner; Stop halts within 1 s |
| **3. Flow 2 + Flow 1** | 29 Nov | Voice page `/talk`; skills `blinkit_order`, `find_app`, `electricity_bill`; cart read-back + voice edits; `handle_unexpected_screen`; Redroid pool; silence timers; SMS | Dialog state machine (all states, low confidence, slot questions) using `RuleNLU`; Twilio gateway (incoming, stream, audio convert, VAD, barge-in, `speak`) | **M3 + M4**: Blinkit order by voice on the USB phone; keypad call pays the bill on Redroid with an SMS receipt |
| **4. Ship** | 30 Nov | Fixes in own parts; README (ADB setup, Redroid profile, keys table, architecture); **pitch deck PDF** | Fixes in own parts; **fresh-clone test** on another machine; secrets scan; **video edit** (both record their own parts) | **M5**: all checks ticked; submitted well before 11:59 pm |

**If someone finishes a phase early,** they pick up the other person's unchecked items in the same phase, after agreeing who takes what. Never start on the next phase while the current exit check fails.

---

## 12. Environment variables (`.env.example`; all optional)

```
PORT=3000
REDIS_URL=redis://redis:6379/0
LLM_PROVIDER=
LLM_API_KEY=
LLM_MODEL=
WISPR_API_KEY=
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE_NUMBER=
PUBLIC_BASE_URL=
REDROID_HOSTS=
PAYMENT_APPROVAL_LIMIT=2000
STT_CONFIDENCE_THRESHOLD=0.6
SILENCE_REPROMPT_SEC=6
SILENCE_HANGUP_SEC=20
```

---

## 13. Demo video (≤ 3:00)
1. 0:00–0:15: the problem, three users.
2. 0:15–1:05: keypad call in Hindi pays the bill on Redroid; dashboard alongside; SMS arrives.
3. 1:05–1:50: parent's phone, Blinkit order by voice, edit, spoken yes.
4. 1:50–2:30: child's dashboard: dictated command runs on the parent's phone; Stop; Take over.
5. 2:30–2:50: safety: over-limit Approve, "ruko", unknown screen escalates.
6. 2:50–3:00: architecture + close.

## 14. Pitch deck (PDF, all points as text)
1. **Problem and solution.**
2. **Who and how many:** 20 crore+ keypad users; older smartphone owners; their children. Pilot: 200 users, one village cluster + one city, 3 months; targets 80% unassisted, bill paid in under 5 minutes, 60% repeat use, zero payments without a spoken yes.
3. **Dependencies and failure plans:**
   - Wispr Flow STT (behind an interface).
   - LLM (scripted skills work without it; token cap).
   - Twilio (per-minute cost; Exotel in India; missed-call callback).
   - Redroid hosting (leased per task).
   - App UI changes (verify each step, stop and escalate).
   - Play Store Accessibility policy (sideload for the pilot).
4. **Launch plan:** CSC/SHG operators in villages; RWAs + children installing the dashboard in cities.

---

## 15. Rules for AI agents working in this repo
- Read this file and `PROGRESS.md` first. Continue from the last unchecked item; don't restart or re-plan.
- Never commit, push or make the repo public unless a human asks in that turn.
- Never add keys to any file. Never make startup depend on a key, Redroid or a phone.
- After any change, re-run the M0 checks; never report "done" from a clean build alone. Report what was actually run and its output.
- If a check fails, say so with the output. If something is unverified (e.g. Wispr audio format), say it's unverified.

## 16a. Risk checks: do in phase 0, today (27 Nov)

Each check gets a pass/fail line in `PROGRESS.md`. A failure triggers its fallback **now**, not on 29 Nov.

| Check | Owner | How | Fallback if it fails |
|---|---|---|---|
| Wispr API access | Vijeta | Get an API key from the sponsor/Discord; send one test audio clip to the REST endpoint and get text back | Ask organisers on Discord today; meanwhile build against a fake STT that returns typed text |
| Wispr audio format | Vijeta | From the docs + the test: sample rate, encoding, streaming message format | Resample/convert in `audio.py` |
| Redroid runs here | Teammate | `sudo modprobe binder_linux devices="binder,hwbinder,vndbinder"` then `docker run --privileged redroid/redroid:12.0.0_64only` and `adb connect localhost:5555` | Use the Android emulator or a second real phone over ADB for Flow 1 |
| Twilio inbound from Indian phones | Teammate | Trial account: buy a number, point voice webhook at a tunnel, call it from an Indian mobile; check for trial/geo restrictions | Upgrade the account, use a verified caller number for the demo, or Exotel |

## 16. Still to verify (Vijeta, day 1, from Wispr docs and a real call)
- [ ] Wispr WebSocket audio format and sample rate; whether 8 kHz μ-law must be resampled.
- [ ] Wispr auth method (API key vs client token) and whether it can be used from the Android app directly.
- [ ] Whether Wispr returns confidence scores. If not, the low-confidence rule uses: empty or very short text, no digits when digits are expected, or the language flipping mid-session.
- [ ] Wispr quality on Hindi + code-mixed speech.
