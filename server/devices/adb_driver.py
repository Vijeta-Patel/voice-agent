"""AdbDriver: controls a USB phone or a Redroid container through the `adb` CLI."""
import asyncio
import logging
import re
import shutil
from collections.abc import Awaitable, Callable
from difflib import get_close_matches

from server.core.models import Bounds, Screen
from server.devices.base import DeviceError, Direction, Target
from server.devices.ui_tree import find_element, parse_uiautomator_xml

log = logging.getLogger("adb")

Runner = Callable[[list[str]], Awaitable[tuple[int, bytes, bytes]]]

# Common apps for our users. Anything else is resolved from `pm list packages`.
KNOWN_APPS = {
    "whatsapp": "com.whatsapp",
    "blinkit": "com.grofers.customerapp",
    "youtube": "com.google.android.youtube",
    "phonepe": "com.phonepe.app",
    "gpay": "com.google.android.apps.nbu.paisa.user",
    "google pay": "com.google.android.apps.nbu.paisa.user",
    "paytm": "net.one97.paytm",
    "chrome": "com.android.chrome",
    "settings": "com.android.settings",
    "camera": "com.android.camera2",
    "phone": "com.android.dialer",
    "messages": "com.google.android.apps.messaging",
}

KEY_BACK, KEY_HOME = 4, 3


async def _subprocess_runner(args: list[str]) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=20)
    except asyncio.TimeoutError:
        proc.kill()  # don't leave a hung adb behind
        await proc.wait()
        raise DeviceError(f"adb timed out: {' '.join(args[-4:])}") from None
    return proc.returncode or 0, out, err


def adb_base(server_host: str = "", server_port: int = 5037) -> list[str]:
    base = ["adb"]
    if server_host:
        base += ["-H", server_host, "-P", str(server_port)]
    return base


def escape_input_text(text: str) -> str:
    """`adb shell input text` needs spaces as %s and shell metacharacters escaped.
    Note: `input text` only types ASCII. Hindi/Indic text needs the companion app (ACTION_SET_TEXT)."""
    out = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in "\\'\"`$&|;<>()[]{}*?!~#%^":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


async def list_adb_devices(server_host: str = "", server_port: int = 5037, runner: Runner | None = None) -> list[str]:
    runner = runner or _subprocess_runner
    if runner is _subprocess_runner and not shutil.which("adb"):
        return []
    try:
        code, out, _ = await runner(adb_base(server_host, server_port) + ["devices"])
    except (OSError, asyncio.TimeoutError):
        return []
    if code != 0:
        return []
    serials = []
    for line in out.decode(errors="replace").splitlines()[1:]:
        parts = line.split()
        if len(parts) == 2 and parts[1] == "device":
            serials.append(parts[0])
    return serials


class AdbDriver:
    kind = "adb"

    def __init__(self, serial: str, server_host: str = "", server_port: int = 5037, runner: Runner | None = None) -> None:
        self.device_id = serial
        self.serial = serial
        self._base = adb_base(server_host, server_port) + ["-s", serial]
        self._run = runner or _subprocess_runner
        self._last_screen: Screen | None = None
        self.last_highlight: Bounds | None = None
        # uiautomator allows one dump at a time; overlapping dumps (task + dashboard) fail or return stale files.
        self.dump_lock = asyncio.Lock()

    async def _adb(self, *args: str) -> bytes:
        code, out, err = await self._run(self._base + list(args))
        if code != 0:
            raise DeviceError(f"adb {' '.join(args)} failed: {err.decode(errors='replace').strip()}")
        return out

    async def _shell(self, *args: str) -> str:
        return (await self._adb("shell", *args)).decode(errors="replace")

    async def connect(self) -> None:
        """For network devices (Redroid `host:5555`)."""
        if ":" in self.serial:
            code, out, err = await self._run(self._base[:-2] + ["connect", self.serial])
            if code != 0 or b"cannot" in out or b"failed" in out:
                raise DeviceError(f"adb connect {self.serial}: {(out + err).decode(errors='replace').strip()}")

    async def get_screen(self) -> Screen:
        async with self.dump_lock:
            raw = ""
            for attempt in range(8):  # "could not get idle state" while the screen animates: wait and retry
                try:
                    raw = (await self._adb("exec-out", "uiautomator", "dump", "/dev/tty")).decode(errors="replace")
                    if "<hierarchy" not in raw:
                        # Some devices can't dump to /dev/tty; fall back to a file (removed first: never stale).
                        await self._shell("rm", "-f", "/sdcard/window_dump.xml")
                        await self._shell("uiautomator", "dump", "/sdcard/window_dump.xml")
                        raw = await self._shell("cat", "/sdcard/window_dump.xml")
                except DeviceError:
                    raw = ""
                if "<hierarchy" in raw:
                    break
                await asyncio.sleep(1.0)
        try:
            screen = parse_uiautomator_xml(raw)
        except Exception as e:  # noqa: BLE001 - "could not get idle state", truncated XML, ...
            raise DeviceError(f"could not read the screen: {raw.strip()[:120] or e}") from e
        screen.activity = await self._current_activity()
        self._last_screen = screen
        return screen

    async def _current_activity(self) -> str:
        try:
            out = await self._shell("dumpsys", "window", "displays")
        except DeviceError:
            return ""
        m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^\s}]+)\}", out)
        return m.group(1) if m else ""

    async def screenshot(self) -> bytes:
        png = await self._adb("exec-out", "screencap", "-p")
        if not png.startswith(b"\x89PNG"):
            raise DeviceError("screencap did not return a PNG")
        return png

    async def _resolve(self, target: Target) -> tuple[int, int]:
        if isinstance(target, tuple):
            return target
        screen = self._last_screen or await self.get_screen()
        el = screen.get(target) or find_element(screen, target)
        if el is None:
            screen = await self.get_screen()
            el = screen.get(target) or find_element(screen, target)
        if el is None:
            raise DeviceError(f"element {target!r} not on screen")
        return el.center

    async def _keyboard_shown(self) -> bool:
        try:
            return "mInputShown=true" in await self._shell("dumpsys", "input_method")
        except DeviceError:
            return False

    async def tap(self, target: Target) -> None:
        x, y = await self._resolve(target)
        w, h = await self._size()
        # The on-screen keyboard covers the lower part of the screen: a tap there would hit a key instead of
        # the button. Close the keyboard first, then find the same element again (the layout moves).
        if y > h * 0.55 and await self._keyboard_shown():
            label = None
            if isinstance(target, str) and self._last_screen is not None:
                el = self._last_screen.get(target)
                label = (el.text or el.desc) if el is not None else None
            await self._shell("input", "keyevent", "4")
            await asyncio.sleep(0.6)
            screen = await self.get_screen()
            if label:
                el = find_element(screen, label)
                if el is not None:
                    x, y = el.center
        await self._shell("input", "tap", str(x), str(y))

    async def type(self, text: str, target: str | None = None) -> None:
        if not text.isascii():
            raise DeviceError("adb `input text` can't type non-ASCII; use the companion app for Indic text")
        if target is not None:
            await self.tap(target)
            await asyncio.sleep(0.3)
        # Always clear the box first (a search box keeps the last query): select all + delete,
        # with "end + backspaces" as a fallback for older Android without `input keycombination`.
        try:
            await self._shell("input", "keycombination", "113", "29")  # CTRL + A
            await self._shell("input", "keyevent", "67")              # DEL
        except DeviceError:
            await self._shell("input", "keyevent", "123", *(["67"] * 60))
        await self._shell("input", "text", escape_input_text(text))

    async def _size(self) -> tuple[int, int]:
        if self._last_screen and self._last_screen.width:
            return self._last_screen.width, self._last_screen.height
        out = await self._shell("wm", "size")
        m = re.search(r"(\d+)x(\d+)", out)
        return (int(m.group(1)), int(m.group(2))) if m else (1080, 2400)

    async def scroll(self, direction: Direction) -> None:
        w, h = await self._size()
        cx, cy = w // 2, h // 2
        dx, dy = w // 3, h // 3
        # "down" = reveal content further down = finger moves up.
        start, end = {
            "down": ((cx, cy + dy), (cx, cy - dy)),
            "up": ((cx, cy - dy), (cx, cy + dy)),
            "right": ((cx + dx, cy), (cx - dx, cy)),
            "left": ((cx - dx, cy), (cx + dx, cy)),
        }[direction]
        await self._shell("input", "swipe", str(start[0]), str(start[1]), str(end[0]), str(end[1]), "300")

    async def resolve_package(self, name_or_package: str) -> str:
        name = name_or_package.strip()
        if "." in name and " " not in name:
            return name
        key = name.casefold()
        out = await self._shell("pm", "list", "packages")
        packages = [line.removeprefix("package:").strip() for line in out.splitlines() if line.startswith("package:")]
        if key in KNOWN_APPS and KNOWN_APPS[key] in packages:
            return KNOWN_APPS[key]  # AOSP names (camera2, dialer) differ on Samsung/Xiaomi: only if installed
        compact = key.replace(" ", "")
        hits = [p for p in packages if compact in p.casefold()]
        if hits:
            return min(hits, key=len)
        close = get_close_matches(compact, [p.rsplit(".", 1)[-1] for p in packages], n=1, cutoff=0.7)
        if close:
            return next(p for p in packages if p.endswith("." + close[0]))
        raise DeviceError(f"app {name_or_package!r} is not installed")

    async def open_app(self, name_or_package: str) -> None:
        pkg = await self.resolve_package(name_or_package)
        out = await self._shell("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
        if "No activities found" in out:
            raise DeviceError(f"{pkg} has no launcher activity")

    async def back(self) -> None:
        await self._shell("input", "keyevent", str(KEY_BACK))

    async def home(self) -> None:
        await self._shell("input", "keyevent", str(KEY_HOME))

    async def highlight(self, bounds: Bounds) -> None:
        # ADB can't draw on the phone; the dashboard draws this box on the screenshot.
        self.last_highlight = bounds
