from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from app.config import settings


def _format_browser_url(host: str, port: int) -> str:
    if host in ("0.0.0.0", ""):
        browser_host = "127.0.0.1"
    elif host == "::":
        browser_host = "::1"
    else:
        browser_host = host
    if ":" in browser_host and not browser_host.startswith("["):
        return f"http://[{browser_host}]:{port}"
    return f"http://{browser_host}:{port}"


def _is_health_up(url: str, timeout: float = 0.35) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{url}/api/health", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            return isinstance(payload, dict) and payload.get("status") == "ok"
    except Exception:
        return False


def _wait_and_open_browser(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _is_health_up(url, timeout=0.4):
            webbrowser.open(url)
            return
        time.sleep(0.2)


def _ensure_stdio_for_pythonw() -> bool:
    """Prevent uvicorn logging formatter crashes when launched via pythonw.exe (stdout/stderr is None)."""
    redirected = False
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        redirected = True
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        redirected = True
    return redirected


def main(argv: list[str] | None = None) -> None:
    had_no_stdio = _ensure_stdio_for_pythonw()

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
        url = _format_browser_url(args.host, args.port)
        # Skip auto-open thread if another server is already answering on this port
        if not _is_health_up(url):
            threading.Thread(
                target=_wait_and_open_browser,
                args=(url,),
                daemon=True,
            ).start()

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        use_colors=False if had_no_stdio else None,
    )


if __name__ == "__main__":
    main()
