"""MCP server (section 8.6): lets any MCP client (Claude Desktop, MCP Inspector, the family) drive a phone.
Mounted on the main app at /mcp (SSE endpoint: /mcp/sse). Every tap/type goes through the safety gate."""

from mcp.server.fastmcp import FastMCP, Image

from server.core.events import log_step
from server.core.safety import PaymentBlocked, forbid_secret_entry, is_payment_action
from server.devices.registry import registry

mcp = FastMCP("phone-agent", instructions=(
    "Control a connected Android phone. Call list_devices, then get_screen to see element ids, "
    "then tap/type by element id. Payment buttons and PIN/password fields are blocked: "
    "the person must press or type those themselves."
))


def _dev(device_id: str):
    dev = registry.get(device_id)
    if dev is None:
        raise ValueError(f"device {device_id!r} not connected; call list_devices")
    return dev


async def _log(device_id: str, action: str, result: str = "ok") -> None:
    await log_step(device_id, say="", action=f"mcp:{action}", result=result)


@mcp.tool()
async def list_devices() -> list[dict]:
    """Connected phones (ADB serials)."""
    await registry.refresh_adb()
    return registry.list()


@mcp.tool()
async def get_screen(device_id: str) -> dict:
    """The current screen: package plus elements with id, text, desc, bounds, clickable, editable."""
    screen = await _dev(device_id).get_screen()
    return {
        "package": screen.package,
        "elements": [
            {k: v for k, v in e.model_dump().items() if v not in ("", False, None)}
            for e in screen.elements if e.text or e.desc or e.clickable or e.editable
        ],
    }


@mcp.tool()
async def tap(device_id: str, element_id: str | None = None, x: int | None = None, y: int | None = None) -> str:
    """Tap an element (id from get_screen) or a point (x, y). Payment buttons are refused."""
    dev = _dev(device_id)
    screen = await dev.get_screen()
    if element_id:
        el = screen.get(element_id)
        if el is None:
            raise ValueError(f"no element {element_id!r} on the current screen; call get_screen again")
    elif x is not None and y is not None:
        el = next((e for e in reversed(screen.elements)
                   if e.clickable and e.bounds[0] <= x <= e.bounds[2] and e.bounds[1] <= y <= e.bounds[3]), None)
    else:
        raise ValueError("give element_id or x and y")
    if is_payment_action(screen, el):
        await _log(device_id, f"tap {(el.text or el.desc) if el else (x, y)} (blocked: payment)", "skipped")
        return "Blocked: this button moves money. The person must press it themselves."
    await dev.tap(element_id if element_id else (x, y))
    await _log(device_id, f"tap {element_id or (x, y)}")
    return "ok"


@mcp.tool(name="type")
async def type_text(device_id: str, text: str, element_id: str | None = None) -> str:
    """Type text, optionally into an element first. PIN/password fields are refused."""
    dev = _dev(device_id)
    screen = await dev.get_screen()
    el = screen.get(element_id) if element_id else None
    try:  # no element_id: every text box on screen is checked (focus could be on a PIN box)
        forbid_secret_entry(el, screen)
    except PaymentBlocked:
        await _log(device_id, "type (blocked: secret field)", "skipped")
        return "Blocked: this is a PIN/password field. The person must type it themselves."
    await dev.type(text, element_id)
    await _log(device_id, f"type {text!r}")
    return "ok"


@mcp.tool()
async def open_app(device_id: str, name: str) -> str:
    """Open an app by name (e.g. 'WhatsApp') or package."""
    await _dev(device_id).open_app(name)
    await _log(device_id, f"open_app {name}")
    return "ok"


@mcp.tool()
async def screenshot(device_id: str) -> Image:
    """PNG of the current screen."""
    return Image(data=await _dev(device_id).screenshot(), format="png")


@mcp.tool()
async def scroll(device_id: str, direction: str = "down") -> str:
    """Scroll up/down/left/right."""
    if direction not in ("up", "down", "left", "right"):
        raise ValueError("direction must be up, down, left or right")
    await _dev(device_id).scroll(direction)  # type: ignore[arg-type]
    await _log(device_id, f"scroll {direction}")
    return "ok"


@mcp.tool()
async def back(device_id: str) -> str:
    """Android Back button."""
    await _dev(device_id).back()
    await _log(device_id, "back")
    return "ok"


@mcp.tool()
async def home(device_id: str) -> str:
    """Android Home button."""
    await _dev(device_id).home()
    await _log(device_id, "home")
    return "ok"
