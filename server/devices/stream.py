"""screen_stream: push ~1 fps screenshots of a device to its dashboard channel while anyone watches."""
import asyncio
import base64
import logging

from server.core.events import bus
from server.core.models import ScreenEvent
from server.devices.base import DeviceError
from server.devices.registry import registry

log = logging.getLogger("stream")


async def screen_stream(device_id: str, fps: float = 1.0, channel: str | None = None,
                        stop_when_unwatched: bool = True) -> None:
    """Runs until cancelled, the device disappears, or (by default) nobody is subscribed."""
    ch = channel or device_id
    period = 1.0 / fps
    last: bytes | None = None
    errors = 0
    while True:
        if stop_when_unwatched and bus.subscriber_count(ch) == 0:
            return
        dev = registry.get(device_id)
        if dev is None:
            return
        t0 = asyncio.get_running_loop().time()
        lock = getattr(dev, "dump_lock", None)
        if lock is not None and lock.locked():  # a task is reading the screen: don't add load, skip this frame
            await asyncio.sleep(period)
            continue
        try:
            png = await dev.screenshot()
            errors = 0
            if png != last:  # identical frame: skip, saves bandwidth
                await bus.publish(ch, ScreenEvent(png_b64=base64.b64encode(png).decode()))
                last = png
        except DeviceError as e:
            errors += 1
            log.warning("screenshot %s failed (%d): %s", device_id, errors, e)
            if errors >= 5:
                return
        await asyncio.sleep(max(0.0, period - (asyncio.get_running_loop().time() - t0)))


class StreamManager:
    """One stream per device, started when a dashboard subscribes."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}

    def ensure(self, device_id: str, fps: float = 1.0) -> None:
        tk = self._tasks.get(device_id)
        if (tk is None or tk.done()) and registry.get(device_id) is not None:
            self._tasks[device_id] = asyncio.create_task(screen_stream(device_id, fps))


streams = StreamManager()
