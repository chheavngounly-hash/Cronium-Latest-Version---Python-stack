"""Start the Cronium server:  python run.py [--port 3000]"""
from __future__ import annotations

import os
import sys

import uvicorn

from app.config import resolve_port


def main(argv: list[str] | None = None) -> None:
    port = resolve_port(sys.argv[1:] if argv is None else argv, os.environ)
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        proxy_headers=True,        # honour X-Forwarded-* from Railway / nginx (was: app.set('trust proxy'))
        forwarded_allow_ips="*",
        server_header=False,       # was: app.disable('x-powered-by')
    )


if __name__ == "__main__":
    main()
