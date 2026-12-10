"""Gemini client access and error classification (port of the helpers in server.ts)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from . import config

JSON_FENCE_START = re.compile(r"^```(?:json)?\s*", re.IGNORECASE)
JSON_FENCE_END = re.compile(r"\s*```$", re.IGNORECASE)


@lru_cache(maxsize=2)
def _client_for_key(api_key: str) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(headers={"User-Agent": "aistudio-build"}),
    )


def get_gemini_client() -> Any | None:
    """FastAPI dependency. ``None`` when GEMINI_API_KEY is not configured."""
    api_key = config.gemini_api_key()
    return _client_for_key(api_key) if api_key else None


def json_config(system_instruction: str, response_schema: dict) -> types.GenerateContentConfig:
    """Same generation settings the TypeScript server used for every AI call.

    ``thinkingConfig`` and ``responseSchema`` are sent as raw REST JSON via ``extra_body``
    (merged into ``generationConfig``) instead of through the SDK's typed fields. Reason: the
    Python SDK (google-genai 3.8.0) rewrites them on the way out -- ``thinking_level`` in
    snake_case, plus an injected ``property_ordering`` list -- so the typed route does not
    produce the request the original Node server sent. ``tests/test_gemini_request.py`` pins
    the exact wire format.
    """
    return types.GenerateContentConfig(
        system_instruction=system_instruction,
        response_mime_type="application/json",
        http_options=types.HttpOptions(
            extra_body={
                "generationConfig": {
                    "thinkingConfig": {"thinkingLevel": "LOW"},
                    "responseSchema": response_schema,
                }
            }
        ),
    )


def strip_json_fences(text: str) -> str:
    """Remove a leading/trailing Markdown code fence the model may wrap JSON in."""
    text = (text or "").strip()
    text = JSON_FENCE_START.sub("", text)
    text = JSON_FENCE_END.sub("", text)
    return text.strip()


def error_status(err: BaseException) -> int:
    """403 (permission), 429 (rate limit) or 502 (anything else)."""
    code = getattr(err, "code", None) if isinstance(err, genai_errors.APIError) else None
    if isinstance(code, int):
        if code == 403:
            return 403
        if code == 429:
            return 429
        return 502
    message = str(err)
    if "403" in message or "PERMISSION_DENIED" in message:
        return 403
    if "429" in message or "RESOURCE_EXHAUSTED" in message:
        return 429
    return 502


def error_message(err: BaseException) -> str:
    """Upstream error text; for API errors the compact JSON body, as the Node SDK reports it."""
    if isinstance(err, genai_errors.APIError) and isinstance(getattr(err, "details", None), dict):
        return json.dumps(err.details, separators=(",", ":"), ensure_ascii=False)
    return str(err) or "Unexpected error calling Gemini API."
