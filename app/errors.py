"""API error type + body parsing that mirrors Express' ``express.json()`` behaviour."""
from __future__ import annotations

import json

from fastapi import FastAPI, Request
from .responses import JSONResponse

from .config import MAX_JSON_BODY_BYTES


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"error": exc.message}, status_code=exc.status)


async def read_json_body(request: Request) -> dict:
    """Return the JSON object body, or ``{}`` when there isn't one.

    Matches ``express.json({ limit: '128kb' })``: only ``application/json`` bodies are
    parsed (anything else yields an empty body), oversized bodies are rejected with 413,
    and malformed JSON is rejected with 400. Arrays are accepted but carry no fields.
    """
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return {}

    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_JSON_BODY_BYTES:
        raise ApiError(413, "Request body is too large.")

    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_JSON_BODY_BYTES:
            raise ApiError(413, "Request body is too large.")
        chunks.append(chunk)

    raw = b"".join(chunks)
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "Invalid JSON body.") from None
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        return {}
    raise ApiError(400, "Invalid JSON body.")
