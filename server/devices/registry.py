"""Connected devices: ADB phones/Redroid found by `adb devices`, plus paired companion apps."""
import secrets
import time

from server.core.config import get_settings
from server.devices.adb_driver import AdbDriver, list_adb_devices
from server.devices.base import DeviceDriver

PAIR_CODE_TTL_SEC = 600


class DeviceRegistry:
    def __init__(self) -> None:
        self._devices: dict[str, DeviceDriver] = {}
        self._pair_codes: dict[str, float] = {}  # code -> expiry
        self._device_tokens: dict[str, str] = {}  # token -> device_id (lets a paired app reconnect)
        self._missing: dict[str, int] = {}
        self.pinned: set[str] = set()  # leased Redroid instances: never auto-removed

    def new_pair_code(self) -> str:
        code = f"{secrets.randbelow(10**6):06d}"
        self._pair_codes[code] = time.time() + PAIR_CODE_TTL_SEC
        return code

    def consume_pair_code(self, code: str) -> bool:
        expiry = self._pair_codes.pop(code, None)
        return expiry is not None and expiry > time.time()

    def issue_device_token(self, device_id: str) -> str:
        token = secrets.token_urlsafe(24)
        self._device_tokens[token] = device_id
        return token

    def check_device_token(self, device_id: str, token: str) -> bool:
        return bool(token) and self._device_tokens.get(token) == device_id

    def register(self, driver: DeviceDriver) -> None:
        self._devices[driver.device_id] = driver

    def remove(self, device_id: str) -> None:
        self._devices.pop(device_id, None)

    def get(self, device_id: str) -> DeviceDriver | None:
        return self._devices.get(device_id)

    async def refresh_adb(self) -> None:
        s = get_settings()
        try:
            serials = await list_adb_devices(s.adb_server_host, s.adb_server_port)
        except Exception:  # noqa: BLE001 - adb hiccup: keep what we have rather than dropping every phone
            return
        for serial in serials:
            self._missing.pop(serial, None)
            if serial not in self._devices:
                self.register(AdbDriver(serial, s.adb_server_host, s.adb_server_port))
        for dev_id, drv in list(self._devices.items()):
            if drv.kind == "adb" and dev_id not in serials:
                # A re-plugged cable or a brief "offline" must not kill a running task: remove after 3 misses.
                self._missing[dev_id] = self._missing.get(dev_id, 0) + 1
                if self._missing[dev_id] >= 3 and dev_id not in self.pinned:
                    self.remove(dev_id)
                    self._missing.pop(dev_id, None)

    def list(self) -> list[dict]:
        return [{"device_id": d.device_id, "kind": d.kind} for d in self._devices.values()]


registry = DeviceRegistry()
