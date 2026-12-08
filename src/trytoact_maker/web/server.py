"""Lance le serveur web : trytoact-maker-web."""

from __future__ import annotations

import logging
import sys

from .config import ConfigError, Settings


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = Settings.from_env()
    except ConfigError as e:
        print(f"Configuration invalide : {e}", file=sys.stderr)
        return 2

    import uvicorn

    from .app import create_app

    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxies,
        server_header=False,
        timeout_keep_alive=5,
        limit_concurrency=200,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
