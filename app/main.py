"""FastAPI application factory — Python replacement for server.ts."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response

from .responses import JSONResponse

from . import config
from .errors import install_error_handlers
from .routes import ai, feedback
from .static import install_static_routes

log = logging.getLogger("cronium")


def create_app() -> FastAPI:
    # No auto-generated docs: /docs and /openapi.json would shadow client-side routes.
    app = FastAPI(title="Cronium", docs_url=None, redoc_url=None, openapi_url=None, default_response_class=JSONResponse)
    app.state.webhook_transport = None
    install_error_handlers(app)

    @app.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
    async def health() -> JSONResponse:
        return JSONResponse({"ok": True})

    @app.api_route("/cronium-prototype.html", methods=["GET", "HEAD"], include_in_schema=False)
    async def standalone_prototype(request: Request) -> Response:
        path = config.prototype_html_path()
        if not path.is_file():
            return PlainTextResponse("Standalone prototype HTML not found", status_code=404)
        headers = {"Cache-Control": "no-store"}
        if request.query_params.get("download") == "1":
            headers["Content-Disposition"] = 'attachment; filename="cronium-prototype.html"'
        return FileResponse(path, media_type="text/html; charset=utf-8", headers=headers)

    app.include_router(ai.router)
    app.include_router(feedback.router)
    install_static_routes(app)  # must be last: contains the catch-all routes

    @app.exception_handler(Exception)
    async def unhandled(_request: Request, exc: Exception) -> JSONResponse:
        log.exception("Unhandled error", exc_info=exc)
        return JSONResponse({"error": "Internal server error."}, status_code=500)

    return app


app = create_app()
