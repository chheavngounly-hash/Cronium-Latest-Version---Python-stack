"""Static file serving for the built React app (port of the Express static middleware).

Behaviour kept from server.ts:
  * gzip-on-the-fly (cached by mtime) for compressible files >= 1 KiB when the client accepts gzip
  * long immutable caching for /assets/*, 1 h for other files, no-store for index.html
  * unknown /api/* paths -> JSON 404 (never the SPA shell)
  * missing assets / file-like URLs -> plain-text 404 (avoids "wrong MIME type" JS errors)
  * every other GET -> index.html (client-side routing)
"""
from __future__ import annotations

import asyncio
import gzip
import posixpath
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response

from .responses import JSONResponse

from . import config

STATIC_ASSET_EXT_RE = re.compile(
    r"\.(?:js|mjs|cjs|css|map|png|jpe?g|gif|svg|webp|ico|woff2?|ttf|eot|json|wasm|txt|xml|pdf|mp4|webm|mp3|wav)$",
    re.IGNORECASE,
)
COMPRESSIBLE_EXT_RE = re.compile(r"\.(?:html|js|mjs|cjs|css|svg|json|txt|xml|md)$", re.IGNORECASE)

CONTENT_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".cjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

# Types Express (mime package) reports differently from Python's mimetypes guess.
FILE_TYPE_OVERRIDES = {
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

NO_STORE = {
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
    "Expires": "0",
}

_gzip_cache: dict[Path, tuple[bytes, int]] = {}


def _cache_control(url_path: str) -> str:
    if url_path.startswith("/assets/") or "/assets/" in url_path:
        return "public, max-age=31536000, immutable"
    return "public, max-age=3600"


def resolve_in_dist(url_path: str) -> Path | None:
    """Map a URL path to a real file inside dist/, or None (traversal, dotfiles, directories)."""
    dist = config.dist_dir()
    rel = posixpath.normpath("/" + url_path).lstrip("/")
    if not rel or any(part.startswith(".") for part in rel.split("/")):
        return None  # express.static ignores dotfiles
    try:
        candidate = (dist / rel).resolve()
        if not candidate.is_relative_to(dist) or not candidate.is_file():
            return None
    except (OSError, ValueError):
        return None
    return candidate


def _gzip_bytes(path: Path, mtime_ns: int) -> bytes:
    cached = _gzip_cache.get(path)
    if cached and cached[1] == mtime_ns:
        return cached[0]
    data = gzip.compress(path.read_bytes(), compresslevel=6)
    if len(_gzip_cache) > 100:
        _gzip_cache.clear()
    _gzip_cache[path] = (data, mtime_ns)
    return data


async def _serve_gzip(request: Request, url_path: str, file_path: Path) -> Response | None:
    if "gzip" not in request.headers.get("accept-encoding", ""):
        return None
    if not COMPRESSIBLE_EXT_RE.search(url_path) or url_path.endswith("/index.html"):
        return None
    stat = file_path.stat()
    if stat.st_size < 1024:
        return None
    body = await asyncio.to_thread(_gzip_bytes, file_path, stat.st_mtime_ns)
    headers = {
        "Content-Encoding": "gzip",
        "Vary": "Accept-Encoding",
        "Cache-Control": _cache_control(url_path),
        "Content-Length": str(len(body)),
    }
    media_type = CONTENT_TYPES.get(file_path.suffix.lower(), "application/octet-stream")
    if request.method == "HEAD":
        return Response(status_code=200, headers={**headers, "Content-Type": media_type})
    return Response(content=body, media_type=media_type, headers=headers)


def install_static_routes(app: FastAPI) -> None:
    @app.api_route("/api", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], include_in_schema=False)
    @app.api_route("/api/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], include_in_schema=False)
    async def api_not_found(rest: str = "") -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"error": "Not found"}, status_code=404)

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def spa(request: Request, full_path: str) -> Response:
        url_path = "/" + full_path

        file_path = resolve_in_dist(url_path)
        if file_path is not None:
            gz = await _serve_gzip(request, url_path, file_path)
            if gz is not None:
                return gz
            media_type = FILE_TYPE_OVERRIDES.get(file_path.suffix.lower())  # else guessed from the extension
            if file_path.name == "index.html":
                return FileResponse(file_path, media_type=media_type, headers=NO_STORE)
            return FileResponse(file_path, media_type=media_type, headers={"Cache-Control": _cache_control(url_path)})

        # Never fall through missing assets to index.html (avoids JS MIME-type mismatch errors).
        if url_path.startswith("/assets/") or STATIC_ASSET_EXT_RE.search(url_path):
            return PlainTextResponse("Asset not found", status_code=404)

        index = config.dist_dir() / "index.html"
        if not index.is_file():
            return PlainTextResponse(
                "Cronium frontend build not found.\n"
                "Build it first:  cd frontend && npm ci && npm run build\n"
                "(or run the Vite dev server: cd frontend && npm run dev)\n",
                status_code=503,
            )
        return FileResponse(index, headers={**NO_STORE, "Vary": "Accept-Encoding"})

    @app.api_route("/{full_path:path}", methods=["POST", "PUT", "PATCH", "DELETE", "OPTIONS"], include_in_schema=False)
    async def other_methods(full_path: str) -> PlainTextResponse:  # noqa: ARG001
        return PlainTextResponse("Not found", status_code=404)
