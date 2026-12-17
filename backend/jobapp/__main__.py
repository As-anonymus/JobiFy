import argparse
import os
import sys
from pathlib import Path

import uvicorn

from jobapp.main import create_app
from jobapp.tls import use_system_trust

ALLOWED_HOST = "127.0.0.1"
# Windows: keep the PC from sleeping while the server runs (the Mac uses `caffeinate -i` in its launch agent).
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def keep_awake() -> bool:
    """Ask Windows not to sleep while this process runs (the screen may still turn off). Elsewhere a no-op."""
    if sys.platform != "win32":
        return False
    import ctypes
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))


def load_env_file(path: Path) -> None:
    """JOBAPP_* settings from a KEY=VALUE file (a Windows startup task can't set environment variables).
    Variables already set in the environment win."""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key.startswith("JOBAPP_"):
            os.environ.setdefault(key, value.strip('"'))


def log_to(folder: Path) -> None:
    """Send output to server.out.log / server.err.log (a windowless Windows process has no console)."""
    folder.mkdir(parents=True, exist_ok=True)
    sys.stdout = open(folder / "server.out.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    sys.stderr = open(folder / "server.err.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115


def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    parser = argparse.ArgumentParser(prog="jobapp")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the web server")
    serve.add_argument("--host", default=ALLOWED_HOST)
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--env-file", type=Path, help="read JOBAPP_* settings from this KEY=VALUE file")
    serve.add_argument("--log-dir", type=Path, help="write output to server.out.log / server.err.log here")
    args = parser.parse_args(argv)
    if args.log_dir:
        log_to(args.log_dir)
    if args.env_file:
        load_env_file(args.env_file)

    if args.host != ALLOWED_HOST:
        print(f"Only {ALLOWED_HOST} is allowed", file=sys.stderr)
        return 2
    keep_awake()
    uvicorn.run(create_app(), host=args.host, port=args.port, workers=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
