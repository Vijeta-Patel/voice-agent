# PROGRESS

Read `requirements.md` first. Continue from the first unchecked item. Record what was actually run.

## Decisions
- 27 Nov: **Round 2 demo uses ADB only.** No companion app; Flow 2 voice input comes from the voice page `/talk` (Vijeta, Phase 3). `android/` removed from the repo on 29 Nov (still in git history, commit 4e4d13a).

## Phase 0: Contracts (done 27 Nov)
- [x] `server/devices/base.py`: DeviceDriver protocol + FakeDriver
- [x] `server/models.py`: Screen/UIElement (7.2), dashboard events (7.4), NLUResult, Session
- [x] `server/session/base.py` SessionStore interface (+ memory and Redis implementations)
- [x] `server/brain/skills/base.py`: `Step` + `run_steps` signature (body = Phase 2, teammate)
- [x] `server/brain/safety.py`: gate signatures; `is_payment_action`, `forbid_secret_entry`, `guard_single_payment`, `needs_family_approval`, `require_spoken_consent` implemented; `cancel_all` = Phase 2
- [x] Endpoint stubs (7.5): `/health`, `/api/config`, `/api/devices`, `/api/devices/{id}/screen|screenshot`, `/api/pair`, `WS /ws/device`, `WS /ws/dashboard/{channel}`
- [x] compose + Dockerfile
- [ ] **Risk checks 16a**: NOT DONE. Wispr API access/format (Vijeta), Redroid on this machine (`lsmod` shows no binder module loaded), Twilio trial from India (teammate)

## Phase 1: Foundations
### Vijeta
- [x] Helpers + unit tests: `normalize_spoken_number`, `group_digits_for_speech`, `amount_to_speech`, `detect_language`, `classify_yes_no`, `is_stop_command`: `tests/test_nlu_helpers.py` passes
- [x] `t()` prompt table (hi + en, all keys)
- [-] **DROPPED for Round 2.** Android companion app source removed 29 Nov; recoverable from commit 4e4d13a.
### Teammate (done here as a head start)
- [x] **M0 skeleton**: verified 27 Nov with `docker compose up --build`, no `.env`: `/health` → ok; `/api/config` all false, redis true; dashboard page shows "key not set"; pairing code issued; 0 errors in app logs
- [x] `parse_ui_tree` + `find_element` with fixture `tests/fixtures/launcher_dump.xml`
- [~] AdbDriver: implemented and unit-tested with a fake adb runner. **Not yet run against a real phone** (no `adb` on the dev machine)
- [x] EventBus + `log_step`

### Phase 1 exit check
- [x] M0 passes
- [ ] AdbDriver returns a real Screen from a USB phone: needs `sudo apt install adb` + phone with USB debugging, then `curl localhost:3000/api/devices` and `/api/devices/<serial>/screen`
- [x] Helper tests pass (62 tests total, `pytest -q`)

## Phase 2: Device control + Flow 3
### Vijeta (29 Nov)
- [x] `RuleNLU` + `NLU.parse` + `clarify` (`server/brain/nlu/intent.py`): all 7 intents, slots provider/consumer_no/items+qty/app/otp, digit-expecting states. `LLMNLU` hook exists, not built (optional). Tests: `tests/test_intent.py`
- [x] Safety gate rest: `cancel_all`, `wait_family_approval` + `server/brain/runtime.py` (Planner/Dialog/timers register tasks + cancel hooks there; `runtime.check(sid)` before each action). Endpoints `POST /api/sessions/{sid}/stop`, `POST /api/sessions/{sid}/approval {"approved":bool}`. Test: Stop halts a running task in < 1 s
- [x] `screen_stream` (`server/devices/stream.py`): ~1 fps to `/ws/dashboard/{device_id}`, starts when a dashboard subscribes, skips identical frames, stops when unwatched. Tested with FakeDriver only
- [x] MCP server at `/mcp/sse` (`server/mcp_server/server.py`), 9 tools; payment taps (incl. by x,y) and PIN typing refused. Verified: real MCP client over SSE lists tools + calls `list_devices` (empty: no phone attached)
- [~] Wispr client (`server/voice/wispr.py`): REST `transcribe` + WebSocket `stream`, `FakeSTT` when no key. Tested only against a local fake server built from the docs. **NOT run against real Wispr (no key).** Docs are inconsistent; unverified: WAV header per packet (`PACKET_AS_WAV`), `volumes` meaning, no confidence returned
- Checked 29 Nov: `pytest` 86 passed; `docker compose build` + `up` with no `.env`: `/health` ok, `/mcp/sse` responds, no tracebacks
- Phase 2 exit check (M1 + M2 on a USB phone) NOT run: needs a phone over ADB and teammate's Planner

## Phase 3: Flow 2 + Flow 1
### Vijeta (29 Nov) - all built + unit-tested on fakes; NONE run on a real phone/Redroid yet
- [~] Voice page `GET /talk` + `WS /ws/talk/{device_id}` (`server/voice/talk.html`, `talk.py`): device picker, tap-to-talk mic (browser downsamples to 16 kHz PCM16 -> Wispr REST), typed fallback, large captions, browser speechSynthesis, Stop, cart panel. `TalkAgent` routes open/find app + Blinkit order -> cart review -> voice edits -> spoken yes -> gate -> pay -> "enter PIN yourself". Teammate's Dialog can replace `TalkAgent.on_text`. Mic needs https or localhost (browser rule)
- [~] Skills: `find_app` (home pages + drawer, highlight on dashboard screenshot), `blinkit_order` (+ `pay_steps`, `cart_from_screen`), `electricity_bill` (fetch/read_bill/pay/read_receipt). Blinkit labels are guesses: verify on the phone
- [x] Demo bill portal `GET /demo/bill` (marked demo, no real provider). Redroid opens it at `BILL_SITE_URL` (default docker gateway `172.17.0.1:3000`)
- [x] `Cart.read_back` / `apply_edit` (remove / set qty / add), `sync_cart_edit` mirrors edits on Blinkit's cart (best effort)
- [x] `handle_unexpected_screen` (`brain/unexpected.py`): update/rate/ad/permission/location/notification popups dismissed once; login/error/unknown escalate
- [x] `brain/execute.py`: uses teammate's `run_steps` when implemented, local loop until then
- [x] `SilenceTimer` (`voice/silence.py`), SMS (`notify/sms.py`: mock outbox on bus channel `sms`, Twilio REST when keys set, `format_receipt`, `format_callback`), `RedroidPool` (`devices/redroid.py`)
- Checked 29 Nov: `pytest` 100 passed; docker build + up, no `.env`: `/talk`, `/demo/bill`, `/` return 200, no errors in logs
- Not wired yet (teammate's side): Flow 1 phone-call path (Twilio gateway + Dialog) calling `pool.lease`, `electricity_bill`, `SilenceTimer`, `get_sms().send`

## Phase 4 (Vijeta, drafted 29 Nov)
- [x] `LLMNLU` (`server/brain/nlu/llm.py`): Anthropic SDK, structured JSON, `claude-opus-5-5` default, only when rules < 0.9 confidence and `LLM_PROVIDER=anthropic`; errors fall back to rules. Tested with a fake client only, never against the real API
- [x] README.md (run, keys table, ADB setup, Redroid, MCP, safety, architecture diagram)
- [~] Pitch deck: 9 slides drafted in Claude Slides (private link, download as PDF). Bracketed placeholders to fill: team names, pilot size, prices, cost per call, video link
- [x] Handoff note for teammate: `~/Desktop/voice-agent-handoff-to-teammate.md` (not in repo)
- `pytest` 102 passed

## Known limitations
- `adb shell input text` can't type Hindi/Indic text; AdbDriver raises a clear error. Indic typing goes through the companion app (`ACTION_SET_TEXT`).
- Device tokens live in server memory: after a server restart the app must pair again.
- Hindi number parsing covers 0–99 words, multipliers (sau/hazaar/lakh) and digit-by-digit speech; Tamil/Telugu/Kannada/Bengali number *words* are not parsed yet (their digits are).
- App screenshots are full-size PNG; may need downscaling for 1 fps streaming.
