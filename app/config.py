"""Runtime configuration. Environment is read at call time so tests can override it."""
from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"

# Same default model id as the original server.ts. Override with GEMINI_MODEL.
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"

MAX_JSON_BODY_BYTES = 128 * 1024  # express.json({ limit: '128kb' })


def dist_dir() -> Path:
    """Directory holding the built React app (``npm run build`` in frontend/)."""
    return Path(os.environ.get("CRONIUM_DIST_DIR") or FRONTEND_DIR / "dist").resolve()


def prototype_html_path() -> Path:
    return Path(os.environ.get("CRONIUM_PROTOTYPE_HTML") or FRONTEND_DIR / "cronium-prototype.html")


def feedback_dir() -> Path:
    return Path(os.environ.get("CRONIUM_DATA_DIR") or ROOT_DIR / ".data")


def feedback_csv_path() -> Path:
    return feedback_dir() / "feedback-submissions.csv"


def gemini_api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def gemini_model() -> str:
    return (os.environ.get("GEMINI_MODEL") or "").strip() or DEFAULT_GEMINI_MODEL


def _positive_int(value: object) -> int | None:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def resolve_port(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Pick the listen port.

    Order: ``--port N`` / ``--port=N`` > ``PORT`` > ``DEFAULT_APP_PORT`` > 3000.
    As in the original server, if ``PORT`` equals ``NGINX_PORT`` (a preview container
    where nginx fronts the app) the app listens on ``DEFAULT_APP_PORT``/3000 instead.
    """
    args = list(argv)
    for i, arg in enumerate(args):
        if arg == "--port" and i + 1 < len(args):
            parsed = _positive_int(args[i + 1])
            if parsed:
                return parsed
        elif arg.startswith("--port="):
            parsed = _positive_int(arg[len("--port="):])
            if parsed:
                return parsed

    fallback = _positive_int(env.get("DEFAULT_APP_PORT")) or 3000
    env_port = _positive_int(env.get("PORT"))
    nginx_port = _positive_int(env.get("NGINX_PORT"))
    if nginx_port and env_port == nginx_port:
        return fallback
    return env_port or fallback
