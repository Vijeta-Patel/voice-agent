"""skills.find_app: "WhatsApp nahi mil raha" -> find its icon on the home screen, highlight it, open it.
ADB can't draw on the phone, so the highlight is shown on the dashboard screenshot."""
import base64

from server.agent.prompts import t
from server.agent.skills.base import Step
from server.agent.skills.common import open_step
from server.core.events import bus
from server.core.models import Bounds, ScreenEvent
from server.devices.base import DeviceDriver


async def locate_icon(dev: DeviceDriver, app: str, pages: int = 4) -> Bounds | None:
    """Home screen, then swipe through up to `pages` pages looking for the icon."""
    await dev.home()
    for i in range(pages):
        screen = await dev.get_screen()
        want = app.casefold()
        # Icon labels only, exact or prefix ("WhatsApp" / "WhatsApp Business"); "Phone" must not match "PhonePe".
        el = next((e for e in screen.elements if e.bounds != (0, 0, 0, 0)
                   and any(f.strip().casefold() == want or f.strip().casefold().startswith(want + " ")
                           for f in (e.text, e.desc) if f)), None)
        if el is not None:
            return el.bounds
        if i < pages - 1:
            # next home page; last try: swipe up from the middle (finger moves up = scroll "down") for the app drawer
            await dev.scroll("right" if i < pages - 2 else "down")
    return None


def find_app_steps(app: str, package: str | None, lang: str, channel: str) -> list[Step]:
    found: dict = {}

    async def find_and_highlight(dev: DeviceDriver) -> None:
        bounds = await locate_icon(dev, app)
        found["bounds"] = bounds
        if bounds:
            await dev.highlight(bounds)
            png = await dev.screenshot()
            await bus.publish(channel, ScreenEvent(png_b64=base64.b64encode(png).decode(), highlight=bounds))

    return [
        Step(say=t("app_found", lang, app=app), action=find_and_highlight,
             expect=lambda s: True, label=f"find {app}"),
        open_step(app, package, lang),
    ]
