from __future__ import annotations

import argparse
import os

import uvicorn


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_port = int(os.environ.get("DOCFORGE_API_PORT") or os.environ.get("PORT") or "8000")
    parser = argparse.ArgumentParser(description="DocForge Office FastAPI sidecar entrypoint")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind")
    parser.add_argument("--port", type=int, default=default_port, help="Port to listen on")
    return parser.parse_args(argv)


def build_uvicorn_config(port: int, host: str = "127.0.0.1") -> uvicorn.Config:
    """Configure Uvicorn for local desktop sidecar mode."""
    os.environ.setdefault("DOCFORGE_RUNTIME", "desktop")
    from app.main import app

    return uvicorn.Config(
        app=app,
        host=host,
        port=port,
        log_level="info",
        access_log=False,
    )


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    config = build_uvicorn_config(port=args.port, host=args.host)
    server = uvicorn.Server(config)
    server.run()


if __name__ == "__main__":
    main()
