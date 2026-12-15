from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser

import uvicorn

from app.config import settings


def _wait_and_open_browser(host: str, port: int, url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.15)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Start the ShopMonitor server.")
    parser.add_argument("--host", default=settings.host, help="Bind host")
    parser.add_argument("--port", type=int, default=settings.port, help="Bind port")
    parser.add_argument(
        "--reload",
        action="store_true",
        default=settings.reload,
        help="Enable auto-reload",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the app URL in the default browser",
    )
    args = parser.parse_args(argv)

    should_open = settings.open_browser and not args.no_browser
    if should_open:
        browser_host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
        url = f"http://{browser_host}:{args.port}"
        threading.Thread(
            target=_wait_and_open_browser,
            args=(browser_host, args.port, url),
            daemon=True,
        ).start()

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
