"""AI endpoints: profile editing, server invite notes, and AI server creation."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, Request
from ..responses import JSONResponse

from .. import config
from ..errors import read_json_body
from ..gemini import (
    error_message,
    error_status,
    get_gemini_client,
    json_config,
    strip_json_fences,
)
from ..jsutil import clean_list, trimmed, utf16_len

router = APIRouter()
log = logging.getLogger("cronium")

NO_KEY_LONG = "Gemini API key is not configured. Please check your API key in Settings > Secrets."
PROMPT_TOO_LONG = "Prompt is too long. Please keep it under 800 characters."


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _gemini_failure(err: BaseException, generic_prefix: str) -> JSONResponse:
    status = error_status(err)
    if status == 403:
        message = "Gemini API permission denied. Please verify your API key in Settings > Secrets."
    elif status == 429:
        message = "AI rate limit reached. Please wait a moment and try again."
    else:
        message = f"{generic_prefix}: {error_message(err)}"
    return _error(status, message)


# --------------------------------------------------------------------------- edit-profile

ALLOWED_FRAME_IDS = ["none", "open_to_collab", "founder", "builder", "mentor", "cronium_core"]

EDIT_PROFILE_SYSTEM = "\n".join([
    "You are an executive personal branding and profile customization assistant inside the Cronium professional community platform.",
    "Given the user's current profile and their natural-language customization prompt, return an updated profile JSON object.",
    "Rules:",
    "- Preserve the user's existing displayName, institutions, and factual details unless the prompt asks to change or refine them.",
    "- Make roleTitle crisp and executive (under 85 characters).",
    "- Make bio compelling, authentic, and concise (1 to 3 sentences, under 260 characters).",
    "- Choose recommendedFrameId strictly from: none, open_to_collab, founder, builder, mentor, cronium_core. Never suggest Open to Work or Hiring.",
    '- Only set recommendedCoverId to one of the available cover IDs if the user asks for a theme, aesthetic, vibe, or background change; otherwise return an empty string "".',
    "- Provide a concise 1-sentence summary describing the edits made.",
])

EDIT_PROFILE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "displayName": {"type": "STRING", "description": "Updated display name."},
        "roleTitle": {"type": "STRING", "description": "Updated role and focus headline."},
        "bio": {"type": "STRING", "description": "Updated concise executive bio."},
        "primaryInstitution": {"type": "STRING", "description": "Primary company, lab, or organization."},
        "secondaryInstitution": {"type": "STRING", "description": "Secondary institution or alma mater, or empty string."},
        "recommendedFrameId": {"type": "STRING", "description": "One of: none, open_to_collab, founder, builder, mentor, cronium_core."},
        "recommendedCoverId": {"type": "STRING", "description": "Matching curated cover ID if requested, otherwise empty string."},
        "summary": {"type": "STRING", "description": "Concise 1-sentence summary of edits made."},
    },
    "required": [
        "displayName", "roleTitle", "bio", "primaryInstitution",
        "secondaryInstitution", "recommendedFrameId", "recommendedCoverId", "summary",
    ],
}


def _as_fields(parsed: Any) -> dict:
    """Mimic JS property access on parsed JSON: ``null`` throws, other non-objects have no fields."""
    if parsed is None:
        raise TypeError("Cannot read properties of null")
    return parsed if isinstance(parsed, dict) else {}


def _text_field(parsed: dict, key: str) -> str | None:
    """Trimmed string value, or None when missing / not a string / blank."""
    value = parsed.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


@router.post("/api/ai/edit-profile")
async def edit_profile(request: Request, ai: Any = Depends(get_gemini_client)) -> JSONResponse:
    body = await read_json_body(request)
    raw_prompt = trimmed(body.get("prompt"))
    if not raw_prompt:
        return _error(400, "Please enter a prompt describing how you want to customize your profile.")
    if utf16_len(raw_prompt) > 800:
        return _error(400, PROMPT_TOO_LONG)
    if ai is None:
        return _error(500, NO_KEY_LONG)

    current = body.get("currentProfile")
    current = current if isinstance(current, dict) else {}

    def field(key: str) -> str:
        value = current.get(key)
        return value if isinstance(value, str) else ""

    covers = current.get("availableCovers")
    if isinstance(covers, list):
        available_covers = ", ".join(
            f"{c.get('id', '')} ({c.get('name', '')} - {c.get('tag', '')})"
            for c in covers if isinstance(c, dict)
        )
    else:
        available_covers = "cover_skyscrapers, cover_alpine, cover_botanical, cover_sunset, cover_nordic"

    display_name = field("displayName") or "Jennies Vance"
    user_message = "\n".join([
        "Current Profile:",
        f"- Display Name: {display_name}",
        f"- Role & Focus: {field('roleTitle')}",
        f"- Bio: {field('bio')}",
        f"- Primary Institution: {field('primaryInstitution')}",
        f"- Secondary Institution: {field('secondaryInstitution')}",
        f"- Current Frame: {field('avatarFrame') or 'none'}",
        f"- Current Cover ID: {field('coverId')}",
        f"- Available Cover IDs: {available_covers}",
        "",
        f'User Customization Prompt: "{raw_prompt}"',
    ])

    try:
        response = await ai.aio.models.generate_content(
            model=config.gemini_model(),
            contents=user_message,
            config=json_config(EDIT_PROFILE_SYSTEM, EDIT_PROFILE_SCHEMA),
        )
        raw_text = strip_json_fences(response.text or "")
        if not raw_text:
            return _error(502, "AI returned an empty response. Please try again.")

        parsed = _as_fields(json.loads(raw_text))

        frame = parsed.get("recommendedFrameId")
        current_frame = field("avatarFrame")
        if isinstance(frame, str) and frame in ALLOWED_FRAME_IDS:
            safe_frame = frame
        elif current_frame and current_frame in ALLOWED_FRAME_IDS:
            safe_frame = current_frame
        else:
            safe_frame = "none"

        def keep(key: str) -> str:
            value = parsed.get(key)
            return value.strip() if isinstance(value, str) else field(key)

        return JSONResponse({
            "displayName": _text_field(parsed, "displayName") or field("displayName") or "Jennies Vance",
            "roleTitle": _text_field(parsed, "roleTitle") or field("roleTitle"),
            "bio": _text_field(parsed, "bio") or field("bio"),
            "primaryInstitution": keep("primaryInstitution"),
            "secondaryInstitution": keep("secondaryInstitution"),
            "recommendedFrameId": safe_frame,
            "recommendedCoverId": trimmed(parsed.get("recommendedCoverId")),
            "summary": _text_field(parsed, "summary") or "Customized your profile based on your prompt.",
        })
    except Exception as err:  # noqa: BLE001 - mirrors the catch-all in server.ts
        return _gemini_failure(err, "Could not customize profile with AI")


# --------------------------------------------------------------------------- invite-note

INVITE_NOTE_SYSTEM = (
    "Write a warm, friendly, concise 1-to-2 sentence invite note (under 160 characters) inviting "
    "matched peers to join a new Cronium server. Natural human tone, no hashtags, no quotes, "
    "no robotic phrasing."
)

INVITE_NOTE_SCHEMA = {
    "type": "OBJECT",
    "properties": {"inviteNote": {"type": "STRING"}},
    "required": ["inviteNote"],
}


@router.post("/api/ai/invite-note")
async def invite_note(request: Request, ai: Any = Depends(get_gemini_client)) -> JSONResponse:
    body = await read_json_body(request)
    server_name = trimmed(body.get("serverName"))[:80]
    description = trimmed(body.get("description"))[:300]
    current_note = trimmed(body.get("currentNote"))[:240]
    tags = clean_list(body.get("tags"), 6, 50)
    locations = clean_list(body.get("locations"), 5, 50)

    if ai is None:
        return _error(500, "Gemini API key is not configured.")

    contents = "\n".join(line for line in [
        f"Server Name: {server_name or 'Our New Server'}",
        f"Topics: {', '.join(tags) if tags else 'Shared interests'}",
        f"Locations: {', '.join(locations) if locations else 'Global'}",
        f"Description: {description}" if description else "",
        f"Previous draft (write a fresh variation): {current_note}" if current_note else "",
    ] if line)

    try:
        response = await ai.aio.models.generate_content(
            model=config.gemini_model(),
            contents=contents,
            config=json_config(INVITE_NOTE_SYSTEM, INVITE_NOTE_SCHEMA),
        )
        parsed = _as_fields(json.loads(response.text or "{}"))
        note = trimmed(parsed.get("inviteNote"))
        if not note:
            return _error(502, "Failed to generate invite note.")
        return JSONResponse({"inviteNote": note[:220]})
    except Exception as err:  # noqa: BLE001
        log.error("AI invite-note error: %r", err)
        return _error(500, "Could not generate invite note.")


# --------------------------------------------------------------------------- create-group

CREATE_GROUP_SYSTEM = "\n".join([
    "You are Cronium’s AI Community Architect & Peer Matchmaker.",
    "Given a user’s natural-language prompt and/or selected interests, hobbies, goals, and preferred member locations, design a vibrant, focused community server and automatically select the best-matching peers to invite.",
    "Rules:",
    "- Create a crisp, natural, memorable serverName (2–5 words, no emojis, no buzzword clichés). If customName is provided, keep it or lightly polish it.",
    "- Write a concise tagline (under 90 characters) and a welcoming 1–2 sentence description (under 220 characters).",
    '- Pick one clean category string (e.g., "Machine Learning", "Robotics", "Space", "Startups", "Music", "Photography", "Travel", "Gaming", "Design", "Climate Tech", "Biotech", "Security", "Chess", "Culinary", "Physics", "Community").',
    "- Provide 3 to 5 concise topic tags relevant to the prompt and selected bars.",
    '- Provide exactly 4 lowercase hyphenated channels: always include "general" first and "local-conversation" second, plus 2 tailored channels (e.g., "projects", "resources", "weekend-meetups", "showcase"). Each channel needs a crisp 1-line topic.',
    "- Write a warm, authentic welcomeMessage (2–3 sentences) for #general that kicks off conversation among the invited members.",
    "- Write a short, friendly inviteNote (1–2 sentences) sent automatically to invited peers explaining what unites the group.",
    "- From the provided candidateMembers list, select 5 to 8 people who genuinely and directly match the user’s prompt, interests, hobbies, goals, and preferred member locations. NEVER invite people whose background or skills are unrelated to the server topic. Return their exact memberId, a specific 1-sentence matchReason citing concrete overlapping interests/hobbies/goals/location, and 2–3 short sharedSignals.",
    "- ONLY return memberId values that appear verbatim in candidateMembers. Never invent new member IDs.",
])

CREATE_GROUP_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "serverName": {"type": "STRING", "description": "Concise, memorable server name."},
        "tagline": {"type": "STRING", "description": "Punchy 1-line focus tagline."},
        "description": {"type": "STRING", "description": "Welcoming 1-2 sentence server overview."},
        "category": {"type": "STRING", "description": "Primary community category."},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "3 to 5 concise topic tags."},
        "channels": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING", "description": "Lowercase hyphenated channel name."},
                    "topic": {"type": "STRING", "description": "Brief 1-line channel purpose."},
                },
                "required": ["name", "topic"],
            },
            "description": "Exactly 4 channels starting with general and local-conversation.",
        },
        "welcomeMessage": {"type": "STRING", "description": "Warm kickoff message for #general."},
        "inviteNote": {"type": "STRING", "description": "Friendly 1-2 sentence auto-invite message sent to matched peers."},
        "matchedInvites": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "memberId": {"type": "STRING", "description": "Exact ID from candidateMembers."},
                    "matchReason": {"type": "STRING", "description": "1-sentence reason explaining shared interests, hobbies, or goals."},
                    "sharedSignals": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "2 to 3 short shared interest/hobby/goal tags."},
                },
                "required": ["memberId", "matchReason", "sharedSignals"],
            },
            "description": "6 to 8 matched peers selected from candidateMembers.",
        },
    },
    "required": [
        "serverName", "tagline", "description", "category", "tags",
        "channels", "welcomeMessage", "inviteNote", "matchedInvites",
    ],
}


def _normalize_channel_name(name: str) -> str:
    name = name.strip().lower()
    name = re.sub(r"^#", "", name)
    name = re.sub(r"[^a-z0-9-]+", "-", name)
    name = re.sub(r"^-+|-+$", "", name)
    return name[:32]


def _candidate(raw: dict) -> dict:
    def s(key: str, limit: int) -> str:
        return trimmed(raw.get(key))[:limit]

    return {
        "id": s("id", 80),
        "name": s("name", 80),
        "role": s("role", 100),
        "company": s("company", 100),
        "location": s("location", 80),
        "bio": s("bio", 200),
        "skills": clean_list(raw.get("skills"), 8, 60),
    }


@router.post("/api/ai/create-group")
async def create_group(request: Request, ai: Any = Depends(get_gemini_client)) -> JSONResponse:
    body = await read_json_body(request)
    raw_prompt = trimmed(body.get("prompt"))
    custom_name = trimmed(body.get("customName"))

    interests = clean_list(body.get("interests"), 15, 60)
    hobbies = clean_list(body.get("hobbies"), 15, 60)
    goals = clean_list(body.get("goals"), 15, 60)
    locations = clean_list(body.get("locations"), 10, 60)

    if not interests and not hobbies and not goals:
        return _error(400, "Please select at least one Trending Topic before generating a server.")
    if utf16_len(raw_prompt) > 800:
        return _error(400, PROMPT_TOO_LONG)
    if ai is None:
        return _error(500, NO_KEY_LONG)

    raw_candidates = body.get("candidateMembers")
    raw_candidates = raw_candidates if isinstance(raw_candidates, list) else []
    candidates = [
        c for c in (_candidate(x) for x in [x for x in raw_candidates if isinstance(x, dict)][:28])
        if c["id"] and c["name"]
    ]
    allowed_ids = {c["id"] for c in candidates}

    candidate_lines = "\n".join(
        f"- [{c['id']}] {c['name']} | {c['role']} @ {c['company']} ({c['location']}) "
        f"| Skills: {', '.join(c['skills'])} | Bio: {c['bio']}"
        for c in candidates
    )

    def joined(items: list[str], empty: str) -> str:
        return ", ".join(items) if items else empty

    user_message = "\n".join([
        f"Preferred Server Name: {custom_name}" if custom_name else "Preferred Server Name: (Generate an ideal name)",
        f'User Prompt: "{raw_prompt}"' if raw_prompt else "User Prompt: (None — use selected bars below)",
        f"Selected Interests: {joined(interests, 'None')}",
        f"Selected Hobbies: {joined(hobbies, 'None')}",
        f"Selected Goals: {joined(goals, 'None')}",
        f"Preferred Member Locations: {joined(locations, 'Any / Global')}",
        "",
        "Candidate Members to Evaluate for Auto-Invite:",
        candidate_lines or "(No candidate members supplied)",
    ])

    try:
        response = await ai.aio.models.generate_content(
            model=config.gemini_model(),
            contents=user_message,
            config=json_config(CREATE_GROUP_SYSTEM, CREATE_GROUP_SCHEMA),
        )
        raw_text = strip_json_fences(response.text or "")
        if not raw_text:
            return _error(502, "AI returned an empty response. Please try again.")

        parsed = _as_fields(json.loads(raw_text))

        server_name = (_text_field(parsed, "serverName") or "")[:70] or custom_name or "Cronium Builders Circle"
        tagline = (_text_field(parsed, "tagline") or "")[:120] or "Curated group united by shared interests, hobbies, and goals."
        description = (_text_field(parsed, "description") or "")[:280] or tagline
        category = (
            (_text_field(parsed, "category") or "")[:40]
            or (interests[0] if interests else "")
            or (hobbies[0] if hobbies else "")
            or (goals[0] if goals else "")
            or "Community"
        )

        tags = clean_list(parsed.get("tags"), 5, 60)
        fallback_tags = [*interests, *hobbies, *goals][:4]

        channels: dict[str, dict] = {
            "general": {"name": "general", "topic": f"Welcome lounge and open discussion for {server_name}"},
            "local-conversation": {
                "name": "local-conversation",
                "topic": f"Local city meetups, regional hubs & IRL sessions for {server_name}",
            },
        }
        raw_channels = parsed.get("channels")
        for ch in (raw_channels if isinstance(raw_channels, list) else []):
            if not isinstance(ch, dict):
                continue
            name = _normalize_channel_name(ch["name"]) if isinstance(ch.get("name"), str) else ""
            if not name:
                continue
            topic = trimmed(ch.get("topic"))[:140]
            channels[name] = {"name": name, "topic": topic or f"Focused discussions in #{name}"}
        final_channels = list(channels.values())[:4]

        seen: set[str] = set()
        invites: list[dict] = []
        raw_invites = parsed.get("matchedInvites")
        for inv in (raw_invites if isinstance(raw_invites, list) else []):
            if not isinstance(inv, dict):
                continue
            member_id = trimmed(inv.get("memberId"))
            if not member_id or member_id not in allowed_ids or member_id in seen:
                continue
            seen.add(member_id)
            invites.append({
                "memberId": member_id,
                "matchReason": (_text_field(inv, "matchReason") or "")[:180]
                or "Shares aligned interests, hobbies, and goals with this group.",
                "sharedSignals": clean_list(inv.get("sharedSignals"), 3, 60),
            })
        invites = invites[:8]

        return JSONResponse({
            "serverName": server_name,
            "tagline": tagline,
            "description": description,
            "category": category,
            "tags": tags or fallback_tags or ["Community"],
            "channels": final_channels,
            "welcomeMessage": (_text_field(parsed, "welcomeMessage") or "")[:400]
            or f"Welcome to {server_name}! Excited to bring everyone together around our shared interests and goals—drop an intro below.",
            "inviteNote": (_text_field(parsed, "inviteNote") or "")[:260]
            or f"You’ve been invited to {server_name} because we share common interests, hobbies, and goals.",
            "matchedInvites": invites,
        })
    except Exception as err:  # noqa: BLE001
        return _gemini_failure(err, "Could not create server with AI")
