import json

from google.genai import errors as genai_errors

PROFILE = {
    "displayName": "Ada", "roleTitle": "Eng", "bio": "b", "primaryInstitution": "P",
    "secondaryInstitution": "S", "avatarFrame": "builder", "coverId": "cover_alpine",
    "availableCovers": [{"id": "cover_alpine", "name": "Alpine", "tag": "calm"}],
}


def ok(client, url, body):
    r = client.post(url, json=body)
    return r.status_code, r.json()


# ----------------------------------------------------------------------------- edit-profile

def test_edit_profile_normalises_model_output(client, gemini):
    fake = gemini(json.dumps({
        "displayName": "  Ada Lovelace ", "roleTitle": " Founder ", "bio": " Builds. ",
        "primaryInstitution": " AE ", "secondaryInstitution": "", "recommendedFrameId": "hiring",
        "recommendedCoverId": " cover_alpine ", "summary": " Tightened. ",
    }))
    status, body = ok(client, "/api/ai/edit-profile", {"prompt": " founder please ", "currentProfile": PROFILE})
    assert status == 200
    assert body == {
        "displayName": "Ada Lovelace", "roleTitle": "Founder", "bio": "Builds.",
        "primaryInstitution": "AE", "secondaryInstitution": "",
        "recommendedFrameId": "builder",        # 'hiring' is not allowed -> falls back to the current frame
        "recommendedCoverId": "cover_alpine", "summary": "Tightened.",
    }
    call = fake.models.calls[0]
    assert call["model"] == "gemini-4-hydrogen"
    assert 'User Customization Prompt: "founder please"' in call["contents"]
    assert "- Available Cover IDs: cover_alpine (Alpine - calm)" in call["contents"]
    assert "- Current Frame: builder" in call["contents"]


def test_edit_profile_fallbacks_and_fenced_json(client, gemini):
    gemini('```json\n{"displayName": " ", "recommendedFrameId": "mentor"}\n```')
    status, body = ok(client, "/api/ai/edit-profile", {"prompt": "hi", "currentProfile": {"roleTitle": "R"}})
    assert status == 200
    assert body["displayName"] == "Jennies Vance" and body["roleTitle"] == "R"
    assert body["recommendedFrameId"] == "mentor"
    assert body["summary"] == "Customized your profile based on your prompt."


def test_edit_profile_model_env_override(client, gemini, monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "my-model")
    fake = gemini("{}")
    ok(client, "/api/ai/edit-profile", {"prompt": "hi"})
    assert fake.models.calls[0]["model"] == "my-model"


def test_json_array_from_model_is_tolerated_like_js(client, gemini):
    gemini("[1,2,3]")
    status, body = ok(client, "/api/ai/edit-profile", {"prompt": "hi", "currentProfile": PROFILE})
    assert status == 200 and body["displayName"] == "Ada" and body["recommendedFrameId"] == "builder"


def test_empty_and_malformed_model_output(client, gemini):
    gemini("")
    status, body = ok(client, "/api/ai/edit-profile", {"prompt": "hi"})
    assert status == 502 and body["error"] == "AI returned an empty response. Please try again."
    gemini("not json")
    status, body = ok(client, "/api/ai/edit-profile", {"prompt": "hi"})
    assert status == 502 and body["error"].startswith("Could not customize profile with AI: ")
    gemini("null")
    assert ok(client, "/api/ai/edit-profile", {"prompt": "hi"})[0] == 502


def test_gemini_error_mapping(client, gemini):
    def api_error(code, status):
        return genai_errors.APIError(code, {"error": {"code": code, "message": "m", "status": status}})

    gemini(api_error(403, "PERMISSION_DENIED"))
    status, body = ok(client, "/api/ai/edit-profile", {"prompt": "hi"})
    assert status == 403 and body["error"] == "Gemini API permission denied. Please verify your API key in Settings > Secrets."

    gemini(api_error(429, "RESOURCE_EXHAUSTED"))
    status, body = ok(client, "/api/ai/create-group", {"interests": ["AI"]})
    assert status == 429 and body["error"] == "AI rate limit reached. Please wait a moment and try again."

    gemini(api_error(500, "INTERNAL"))
    status, body = ok(client, "/api/ai/create-group", {"interests": ["AI"]})
    assert status == 502
    assert body["error"] == 'Could not create server with AI: {"error":{"code":500,"message":"m","status":"INTERNAL"}}'

    gemini(RuntimeError("503 something PERMISSION_DENIED-ish"))  # non-SDK errors fall back to text matching
    assert ok(client, "/api/ai/edit-profile", {"prompt": "hi"})[0] == 403


# ----------------------------------------------------------------------------- invite-note

def test_invite_note(client, gemini):
    fake = gemini(json.dumps({"inviteNote": "  " + "Join us! " * 40 + "  "}))
    status, body = ok(client, "/api/ai/invite-note", {
        "serverName": "Quantum", "description": "d" * 400, "currentNote": "old",
        "tags": ["a", " ", "b" * 80, 3], "locations": ["Paris"],
    })
    assert status == 200 and len(body["inviteNote"]) == 220
    contents = fake.models.calls[0]["contents"].split("\n")
    assert contents[0] == "Server Name: Quantum"
    assert contents[1] == "Topics: a, " + "b" * 50
    assert contents[2] == "Locations: Paris"
    assert contents[3] == "Description: " + "d" * 300
    assert contents[4] == "Previous draft (write a fresh variation): old"


def test_invite_note_defaults_and_failures(client, gemini):
    fake = gemini(json.dumps({"inviteNote": "Hi"}))
    ok(client, "/api/ai/invite-note", {})
    assert fake.models.calls[0]["contents"] == "Server Name: Our New Server\nTopics: Shared interests\nLocations: Global"
    gemini(json.dumps({"inviteNote": "  "}))
    assert ok(client, "/api/ai/invite-note", {}) == (502, {"error": "Failed to generate invite note."})
    gemini("garbage")
    assert ok(client, "/api/ai/invite-note", {}) == (500, {"error": "Could not generate invite note."})


# ----------------------------------------------------------------------------- create-group

CANDIDATES = [
    {"id": "m1", "name": "Ann", "role": "R", "company": "C", "location": "L", "bio": "B", "skills": ["s1", "s2"]},
    {"id": "m2", "name": "Bob", "role": "R2", "company": "C2", "location": "L2", "bio": "B2", "skills": []},
    {"id": "", "name": "NoId"}, {"id": "m3"}, "junk", None,
]
GROUP_REPLY = {
    "serverName": "   Quantum Tinkerers   ", "tagline": " Hands-on ", "description": "", "category": " Physics ",
    "tags": ["quantum", "  ", "qiskit", 5],
    "channels": [
        {"name": "#General", "topic": " custom "}, {"name": "Weekend Meetups!!", "topic": ""},
        {"name": "projects", "topic": "Build"}, {"name": "---", "topic": "dropped"}, {"name": "resources", "topic": "R"},
    ],
    "welcomeMessage": " Welcome! ", "inviteNote": "",
    "matchedInvites": [
        {"memberId": "m1", "matchReason": " Shares quantum ", "sharedSignals": ["q", "l", "x", "y"]},
        {"memberId": "m1", "matchReason": "dup", "sharedSignals": []},
        {"memberId": "ghost", "matchReason": "not a candidate", "sharedSignals": []},
        {"memberId": "m2", "matchReason": "", "sharedSignals": "nope"},
    ],
}


def test_create_group_builds_safe_response(client, gemini):
    fake = gemini(json.dumps(GROUP_REPLY))
    status, body = ok(client, "/api/ai/create-group", {
        "prompt": "quantum", "customName": "Mine", "interests": ["Quantum"], "hobbies": ["Chess"],
        "goals": ["Learn"], "locations": ["Berlin"], "candidateMembers": CANDIDATES,
    })
    assert status == 200
    assert body["serverName"] == "Quantum Tinkerers" and body["category"] == "Physics"
    assert body["description"] == "Hands-on"                                  # blank -> tagline
    assert body["tags"] == ["quantum", "qiskit"]
    assert [c["name"] for c in body["channels"]] == ["general", "local-conversation", "weekend-meetups", "projects"]
    assert body["channels"][0]["topic"] == "custom"                           # model may rename #general's topic
    assert body["channels"][2]["topic"] == "Focused discussions in #weekend-meetups"
    assert body["welcomeMessage"] == "Welcome!"
    assert body["inviteNote"].startswith("You’ve been invited to Quantum Tinkerers")
    assert body["matchedInvites"] == [
        {"memberId": "m1", "matchReason": "Shares quantum", "sharedSignals": ["q", "l", "x"]},
        {"memberId": "m2", "matchReason": "Shares aligned interests, hobbies, and goals with this group.", "sharedSignals": []},
    ]
    contents = fake.models.calls[0]["contents"]
    assert "Preferred Server Name: Mine" in contents and 'User Prompt: "quantum"' in contents
    assert "- [m1] Ann | R @ C (L) | Skills: s1, s2 | Bio: B" in contents
    assert "[m3]" not in contents and "NoId" not in contents


def test_create_group_fallbacks(client, gemini):
    gemini("{}")
    status, body = ok(client, "/api/ai/create-group", {"goals": ["Learn"]})
    assert status == 200
    assert body["serverName"] == "Cronium Builders Circle" and body["category"] == "Learn"
    assert body["tags"] == ["Learn"] and body["matchedInvites"] == []
    assert [c["name"] for c in body["channels"]] == ["general", "local-conversation"]


def test_create_group_candidate_cap_is_28(client, gemini):
    fake = gemini("{}")
    many = [{"id": f"id{i}", "name": f"N{i}"} for i in range(40)]
    ok(client, "/api/ai/create-group", {"interests": ["AI"], "candidateMembers": many})
    assert fake.models.calls[0]["contents"].count("\n- [id") == 28
