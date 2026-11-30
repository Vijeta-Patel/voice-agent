"""RedroidPool: one Redroid container per task (Flow 1). Hosts from REDROID_HOSTS ("host:5555,host2:5555").
lease(sid) connects ADB and registers the device; release(sid) resets it (clear used apps, go home) and frees it."""
import asyncio
import logging

from server.core.config import get_settings
from server.devices.adb_driver import AdbDriver
from server.devices.base import DeviceError
from server.devices.registry import registry

log = logging.getLogger("redroid")
RESET_PACKAGES = ("com.android.chrome", "org.chromium.webview_shell", "com.android.browser")


class NoFreeDevice(RuntimeError):
    pass


class RedroidPool:
    def __init__(self, hosts: list[str] | None = None) -> None:
        self.hosts = hosts if hosts is not None else get_settings().redroid_list
        self._leases: dict[str, str] = {}  # sid -> host
        self._lock = asyncio.Lock()

    def free(self) -> list[str]:
        return [h for h in self.hosts if h not in self._leases.values()]

    async def lease(self, sid: str) -> AdbDriver:
        async with self._lock:
            if sid in self._leases:
                return registry.get(self._leases[sid])  # type: ignore[return-value]
            free = self.free()
            if not free:
                raise NoFreeDevice("no free Redroid instance" if self.hosts else "REDROID_HOSTS not set")
            host = free[0]
            s = get_settings()
            drv = AdbDriver(host, s.adb_server_host, s.adb_server_port)
            await drv.connect()
            registry.register(drv)
            registry.pinned.add(host)
            self._leases[sid] = host
            log.info("leased %s to %s", host, sid)
            return drv

    async def release(self, sid: str) -> None:
        async with self._lock:
            host = self._leases.pop(sid, None)
        if host is None:
            return
        registry.pinned.discard(host)
        drv = registry.get(host)
        if drv is not None:
            await self.reset(drv)  # type: ignore[arg-type]
        log.info("released %s from %s", host, sid)

    async def reset(self, drv: AdbDriver) -> None:
        """Best effort: wipe browser state (session cookies, typed numbers) and go home.
        Only Redroid/network devices are wiped; a USB phone (someone's own phone) just goes home."""
        for pkg in (RESET_PACKAGES if ":" in drv.device_id else ()):
            try:
                await drv._shell("pm", "clear", pkg)
            except DeviceError:
                pass
        try:
            await drv.home()
        except DeviceError as e:
            log.warning("reset %s: %s", drv.device_id, e)


pool = RedroidPool()
