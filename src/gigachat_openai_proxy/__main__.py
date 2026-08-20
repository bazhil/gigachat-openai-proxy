from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(
        description="OpenAI-compatible HTTP proxy for GigaChat (OpenCode, Crush, ...).",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Path to config.json (also CONFIG_PATH / GIGACHAT_CONFIG_PATH).",
    )
    parser.add_argument("--host", default=None, help="Bind address (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default: 8080).")
    args = parser.parse_args()

    if args.config:
        os.environ["GIGACHAT_CONFIG_PATH"] = str(Path(args.config).resolve())

    # Import after env is set so Settings picks up --config.
    from gigachat_openai_proxy.settings import load_settings

    settings = load_settings()
    host = args.host or settings.host
    port = args.port or settings.port

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-5s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logging.getLogger("gigachat_openai_proxy").info(
        "Bind %s:%s  OpenCode baseURL %s",
        host,
        port,
        settings.openai_base_url,
    )

    uvicorn.run(
        "gigachat_openai_proxy.app:create_app",
        factory=True,
        host=host,
        port=port,
        log_level=settings.log_level.lower(),
        timeout_keep_alive=75,
    )


if __name__ == "__main__":
    main()
