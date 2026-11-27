# PROGRESS

Read `requirements.md` first. Continue from the first unchecked item. Record what was actually run.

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
- [~] Android app source: pairing, `get_screen`, `tap`, `type`, `screenshot` (+ open_app, scroll, back, home). **Written but NOT compiled or run**: no Android SDK/Gradle on the dev machine. No Gradle wrapper yet. Needs: open `android/` in Android Studio, build, install, enable Accessibility, pair.
### Teammate (done here as a head start)
- [x] **M0 skeleton**: verified 27 Nov with `docker compose up --build`, no `.env`: `/health` → ok; `/api/config` all false, redis true; dashboard page shows "key not set"; pairing code issued; 0 errors in app logs
- [x] `parse_ui_tree` + `find_element` with fixture `tests/fixtures/launcher_dump.xml`
- [~] AdbDriver: implemented and unit-tested with a fake adb runner. **Not yet run against a real phone** (no `adb` on the dev machine)
- [x] EventBus + `log_step`

### Phase 1 exit check
- [x] M0 passes
- [ ] AdbDriver returns a real Screen from a USB phone: needs `sudo apt install adb` + phone with USB debugging, then `curl localhost:3000/api/devices` and `/api/devices/<serial>/screen`
- [x] Helper tests pass (62 tests total, `pytest -q`)

## Known limitations
- `adb shell input text` can't type Hindi/Indic text; AdbDriver raises a clear error. Indic typing goes through the companion app (`ACTION_SET_TEXT`).
- Device tokens live in server memory: after a server restart the app must pair again.
- Hindi number parsing covers 0–99 words, multipliers (sau/hazaar/lakh) and digit-by-digit speech; Tamil/Telugu/Kannada/Bengali number *words* are not parsed yet (their digits are).
- App screenshots are full-size PNG; may need downscaling for 1 fps streaming.
