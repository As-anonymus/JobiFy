import argparse
import os
import sys
from pathlib import Path

import uvicorn

from jobapp import logs
from jobapp.config import data_dir
from jobapp.main import create_app
from jobapp.tls import use_system_trust
from jobapp.updater import SERVICE_LABEL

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


def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    parser = argparse.ArgumentParser(prog="jobapp")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the web server")
    serve.add_argument("--host", default=ALLOWED_HOST)
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--env-file", type=Path, help="read JOBAPP_* settings from this KEY=VALUE file")
    serve.add_argument("--log-dir", type=Path, help="write output to a dated server log here (one file a day)")
    args = parser.parse_args(argv)
    if args.log_dir:
        logs.log_to(args.log_dir)
    elif os.environ.get("XPC_SERVICE_NAME") == SERVICE_LABEL:  # the Mac service; in a terminal, print there
        logs.log_to(data_dir() / "logs")
    if args.env_file:
        load_env_file(args.env_file)

    if args.host != ALLOWED_HOST:
        print(f"Only {ALLOWED_HOST} is allowed", file=sys.stderr)
        return 2
    keep_awake()
    uvicorn.run(create_app(), host=args.host, port=args.port, workers=1, log_config=logs.config())
    return 0


if __name__ == "__main__":
    sys.exit(main())
