"""The packaged JobiFy (the Mac app and the Windows install): starts the server and opens it in the browser.

Opened a second time, it only shows the one that is already running. The owner's data lives outside the app, so
replacing or removing the app never touches it."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
HOST = "127.0.0.1"
START_TIMEOUT_S = 90


def default_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "JobiFy"
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "JobiFy"
    return Path.home() / ".local" / "share" / "jobify"


def load_env_file(path: Path) -> None:
    """JOBAPP_* settings from KEY=VALUE lines; what is already in the environment wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, eq, value = line.strip().partition("=")
        if eq and key.strip().startswith("JOBAPP_"):
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def running(port: int) -> bool:
    """Is a JobiFy already answering on this port?"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=2) as r:
            return b'"machine"' in r.read(500)
    except OSError:
        return False


def open_when_ready(port: int) -> None:
    end = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < end:
        if running(port):
            webbrowser.open(f"http://{HOST}:{port}/")
            return
        time.sleep(0.5)


def stay_awake() -> None:
    """No sleep while JobiFy runs, so scans and applications carry on (the screen may still turn off)."""
    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
    elif sys.platform.startswith("win"):
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


async def _browser_check() -> str:
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True, ignore_default_args=[
            "--disable-extensions", "--disable-component-extensions-with-background-pages"])
        try:
            page = await browser.new_page()
            await page.set_content("<title>ok</title>")
            return await page.title()
        finally:
            await browser.close()


def self_check() -> int:
    """For the build: everything the app needs is inside, and it can drive the installed Chrome."""
    import keyring

    from jobapp import companies, skills, tailor  # noqa: F401  (each reads its own data file)
    from jobapp.help import guide  # noqa: F401
    from jobapp.main import create_app  # noqa: F401
    from jobapp.updater import REPO

    missing = [str(p) for p in (BUNDLE / "frontend" / "dist" / "index.html", REPO / "pyproject.toml", tailor.TEMPLATE)
               if not p.is_file()]
    title = asyncio.run(asyncio.wait_for(_browser_check(), 60))
    text = f"missing={missing} chrome={title} keyring={type(keyring.get_keyring()).__module__}\n"
    out = os.environ.get("JOBIFY_CHECK_FILE")  # a windowed Windows program has no console to print to
    if out:
        Path(out).write_text(text, encoding="utf-8")
    elif sys.stdout is not None:
        print(text, end="")
    return 0 if not missing and title == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="JobiFy")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--finish-update", action="store_true")  # run by the updater from a copy of the app
    parser.add_argument("--pid", type=int, default=0)
    parser.add_argument("--installer", type=Path)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--target", default="")
    args, _ = parser.parse_known_args(argv)  # macOS may add arguments of its own

    data = Path(os.environ.setdefault("JOBAPP_DATA_DIR", str(default_data_dir())))
    data.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("JOBAPP_FRONTEND_DIST", str(BUNDLE / "frontend" / "dist"))
    os.environ.setdefault("JOBAPP_KEYRING_SERVICE", "JobiFy app")  # never the secrets of a copy run from the code
    if args.self_check:
        return self_check()
    if args.finish_update:
        from jobapp import app_update, logs

        logs.log_to(data / "logs")
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        previous = app_update.app_path()
        return 0 if app_update.finish(args.pid, args.installer, args.app, previous, args.target, args.port, data) else 1
    if running(args.port):
        if not args.no_browser:
            webbrowser.open(f"http://{HOST}:{args.port}/")
        return 0

    from jobapp import logs

    logs.log_to(data / "logs")
    load_env_file(data / "server.env")

    import uvicorn

    from jobapp.main import create_app
    from jobapp.tls import use_system_trust

    use_system_trust()
    stay_awake()
    if not args.no_browser:
        threading.Thread(target=open_when_ready, args=(args.port,), daemon=True).start()
    return serve(uvicorn, create_app(), args.port, logs.config())


def serve(uvicorn, app, port: int, log_config: dict) -> int:
    """The server on its own thread, the icon on the main one (macOS draws only there), until JobiFy is quit."""
    from jobapp import tray

    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, workers=1, log_config=log_config))

    def stop(*_) -> None:
        server.should_exit = True

    app.state.quit = stop
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, stop)
    control = tray.Control(app, port, stop)

    async def run() -> None:
        control.loop = asyncio.get_running_loop()
        await server.serve()

    thread = threading.Thread(target=lambda: asyncio.run(run()), name="server")
    thread.start()
    try:
        tray.run(control, BUNDLE / "frontend" / "dist" / "icon-192.png", thread.is_alive)
    except Exception:
        logging.getLogger("jobify").exception("the icon could not be shown; JobiFy runs without it")
    while thread.is_alive():
        thread.join(0.5)
    return 0 if server.started else 1


if __name__ == "__main__":
    sys.exit(main())
