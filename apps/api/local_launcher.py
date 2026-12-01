"""Run the extension-managed API on loopback with an authenticated shutdown hook."""

from __future__ import annotations

import os

import uvicorn

from apps.api.main import app


def main() -> None:
    host = os.environ.get("QAG_LOCAL_HOST", "127.0.0.1")
    port = int(os.environ.get("QAG_LOCAL_PORT", "8765"))
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=host,
            port=port,
            workers=1,
            log_level="info",
            access_log=False,
        )
    )
    app.state.qag_uvicorn_server = server
    server.run()


if __name__ == "__main__":
    main()
