"""Pins the exact REST request the real google-genai SDK sends (no network: httpx mock transport).

This is the request the original Node server sent, so if an SDK upgrade changes serialisation
(as 3.8.0 did for thinking_level / property_ordering when using the typed config fields) this fails.
"""
import json

import httpx
import pytest
from google import genai
from google.genai import types

from app.gemini import get_gemini_client
from app.routes.ai import EDIT_PROFILE_SCHEMA, INVITE_NOTE_SCHEMA


@pytest.fixture
def real_sdk(app):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request, json.loads(request.content)))
        text = json.dumps({"inviteNote": "Hello there"})
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}]})

    client = genai.Client(
        api_key="test-key",
        http_options=types.HttpOptions(
            headers={"User-Agent": "aistudio-build"},
            httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        ),
    )
    app.dependency_overrides[get_gemini_client] = lambda: client
    return seen


def test_invite_note_wire_format(client, real_sdk):
    r = client.post("/api/ai/invite-note", json={"serverName": "Quantum"})
    assert r.status_code == 200 and r.json() == {"inviteNote": "Hello there"}

    request, body = real_sdk[0]
    assert request.url.path.endswith("/models/gemini-4-hydrogen:generateContent")  # API version = SDK default
    assert request.headers["x-goog-api-key"] == "test-key"
    assert "aistudio-build" in request.headers["user-agent"]
    assert body["systemInstruction"]["parts"][0]["text"].startswith("Write a warm, friendly, concise")
    assert body["contents"][0]["parts"][0]["text"].startswith("Server Name: Quantum")
    assert body["generationConfig"] == {
        "responseMimeType": "application/json",
        "responseSchema": INVITE_NOTE_SCHEMA,                      # verbatim, no injected property_ordering
        "thinkingConfig": {"thinkingLevel": "LOW"},                # camelCase, as the Node SDK sends it
    }


def test_edit_profile_schema_is_sent_verbatim(client, real_sdk):
    client.post("/api/ai/edit-profile", json={"prompt": "hi"})
    _, body = real_sdk[0]
    assert body["generationConfig"]["responseSchema"] == EDIT_PROFILE_SCHEMA
    assert "property_ordering" not in json.dumps(body) and "thinking_level" not in json.dumps(body)
