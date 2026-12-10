import json

NO_KEY_LONG = "Gemini API key is not configured. Please check your API key in Settings > Secrets."


def test_edit_profile_validation(client):
    url = "/api/ai/edit-profile"
    assert client.post(url, json={}).status_code == 400
    assert client.post(url, json={"prompt": "   "}).json()["error"].startswith("Please enter a prompt")
    assert client.post(url, json={"prompt": 5}).status_code == 400
    r = client.post(url, json={"prompt": "x" * 801})
    assert r.status_code == 400 and r.json()["error"] == "Prompt is too long. Please keep it under 800 characters."
    # no key configured -> 500 (and the 800-char prompt is still accepted)
    r = client.post(url, json={"prompt": "x" * 800})
    assert r.status_code == 500 and r.json()["error"] == NO_KEY_LONG


def test_prompt_limit_counts_utf16_units_like_javascript(client):
    # 401 emoji = 401 code points but 802 UTF-16 units -> rejected, exactly as `.length > 800` did
    assert client.post("/api/ai/edit-profile", json={"prompt": "😀" * 401}).status_code == 400
    assert client.post("/api/ai/edit-profile", json={"prompt": "😀" * 400}).status_code == 500


def test_invite_note_without_key(client):
    r = client.post("/api/ai/invite-note", json={"serverName": "A"})
    assert r.status_code == 500 and r.json() == {"error": "Gemini API key is not configured."}


def test_create_group_validation_order(client):
    url = "/api/ai/create-group"
    r = client.post(url, json={"prompt": "x"})
    assert r.status_code == 400 and "Trending Topic" in r.json()["error"]
    assert client.post(url, json={"hobbies": [" "], "goals": []}).status_code == 400
    assert client.post(url, json={"interests": ["AI"], "prompt": "y" * 801}).status_code == 400
    assert client.post(url, json={"interests": ["AI"]}).json()["error"] == NO_KEY_LONG


def test_body_parsing_matches_express_json(client):
    url = "/api/ai/edit-profile"
    bad = client.post(url, content=b"{nope", headers={"Content-Type": "application/json"})
    assert bad.status_code == 400 and "error" in bad.json()
    big = client.post(url, content=json.dumps({"prompt": "a" * 200_000}), headers={"Content-Type": "application/json"})
    assert big.status_code == 413
    # non-JSON content types are not parsed (empty body), JSON arrays carry no fields
    assert client.post(url, content='{"prompt":"hi"}', headers={"Content-Type": "text/plain"}).status_code == 400
    assert client.post(url, content="[1,2]", headers={"Content-Type": "application/json"}).status_code == 400
    assert client.post(url).status_code == 400
