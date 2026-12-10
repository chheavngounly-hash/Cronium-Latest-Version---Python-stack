"""POST /api/feedback — private CSV log plus optional spreadsheet webhook relay."""
from __future__ import annotations

import asyncio
import os
import re
import threading
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from ..responses import JSONResponse

from .. import config
from ..errors import read_json_body

router = APIRouter()

_csv_lock = threading.Lock()
_URL_IN_TEXT = re.compile(r"https?://[^\s\"'`<>]+", re.IGNORECASE)
_WRAPPING_JUNK = re.compile(r"^[\\\"'`\s]+|[\\\"'`\s]+$")
_FORMULA_PREFIX = re.compile(r"^[=+\-@\t\r]")
_SHAREPOINT_PATH = re.compile(r"/:(x|w|p|b|o):", re.IGNORECASE)

SHAREPOINT_ERROR = (
    'A SharePoint Excel view link cannot accept direct feedback writes. Connect a Power Automate '
    'HTTP webhook URL ("When an HTTP request is received" -> "Add a row into a table") to send '
    "rows into the Excel file."
)


def escape_csv_cell(value: str) -> str:
    """Quote a cell and neutralise spreadsheet formula injection (=, +, -, @, tab, CR)."""
    safe = f"'{value}" if _FORMULA_PREFIX.match(value) else value
    return '"' + safe.replace('"', '""') + '"'


def _append_row_sync(comment: str, submitted_at: str) -> None:
    path = config.feedback_csv_path()
    try:
        with _csv_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            line = f"{escape_csv_cell(submitted_at)},{escape_csv_cell(comment)}\n"
            needs_header = not path.exists()
            with open(path, "a", encoding="utf-8", newline="") as fh:
                if needs_header:
                    fh.write("Submitted At,Comment\n")
                fh.write(line)
    except OSError:
        pass  # read-only filesystems: the original ignores these errors too


def is_sharepoint_viewer_url(raw_url: str) -> bool:
    try:
        parts = urlsplit(raw_url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    if host.endswith("sharepoint.com") and _SHAREPOINT_PATH.search(parts.path):
        return True
    return host == "1drv.ms" or host.endswith("onedrive.live.com")


def _webhook_url_from_env() -> str | None:
    raw = os.environ.get("FEEDBACK_WEBHOOK_URL") or os.environ.get("VITE_FEEDBACK_WEBHOOK_URL") or ""
    raw = _WRAPPING_JUNK.sub("", raw.strip()).strip()
    match = _URL_IN_TEXT.search(raw)
    if not match:
        return None
    url = match.group(0).replace("&amp;", "&")
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc or not parts.hostname:
            return None
    except ValueError:
        return None
    return url


@router.post("/api/feedback")
async def feedback(request: Request) -> JSONResponse:
    body = await read_json_body(request)
    raw_comment = body.get("comment")
    comment = raw_comment.strip() if isinstance(raw_comment, str) else ""
    if not comment:
        return JSONResponse({"error": "Write your feedback or comments before sending."}, status_code=400)

    submitted_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    await asyncio.to_thread(_append_row_sync, comment, submitted_at)

    target = _webhook_url_from_env()
    if target is None:
        return JSONResponse({"ok": True, "mode": "server"})

    if is_sharepoint_viewer_url(target):
        return JSONResponse({"error": SHAREPOINT_ERROR}, status_code=400)

    is_apps_script = "script.google.com" in (urlsplit(target).hostname or "").lower()
    transport = getattr(request.app.state, "webhook_transport", None)  # injected by tests
    try:
        async with httpx.AsyncClient(
            timeout=10.0, follow_redirects=not is_apps_script, transport=transport
        ) as client:
            upstream = await client.post(
                target,
                headers={"Accept": "application/json, text/plain, */*"},
                json={
                    "comment": comment,
                    "feedback": comment,
                    "message": comment,
                    "submittedAt": submitted_at,
                },
            )
    except Exception:  # noqa: BLE001 - timeout, DNS, TLS, ...
        return JSONResponse(
            {"error": "Could not reach the spreadsheet webhook endpoint. Please verify the webhook URL and try again."},
            status_code=502,
        )

    accepted_apps_script_redirect = is_apps_script and 300 <= upstream.status_code < 400
    if not upstream.is_success and not accepted_apps_script_redirect:
        return JSONResponse(
            {
                "error": f"Spreadsheet webhook returned HTTP {upstream.status_code}. "
                "Check that your flow is turned on and accepts JSON POST requests."
            },
            status_code=502,
        )
    return JSONResponse({"ok": True, "mode": "webhook"})
