"""Demo bill portal used by the phone-call bill flow (clearly marked demo, moves no money)."""
import logging
from pathlib import Path

from fastapi import (
    APIRouter,
)
from fastapi.responses import FileResponse

log = logging.getLogger("demo")

router = APIRouter()


@router.get("/demo/bill")
async def demo_bill() -> FileResponse:
    """Demo electricity bill portal for Flow 1 (clearly marked demo; no real provider, no money)."""
    return FileResponse(Path(__file__).parent / "demo" / "bill.html")
