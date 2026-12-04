import argparse
import sys

import uvicorn

from jobapp.main import create_app
from jobapp.tls import use_system_trust

ALLOWED_HOST = "127.0.0.1"


def main(argv: list[str] | None = None) -> int:
    use_system_trust()
    parser = argparse.ArgumentParser(prog="jobapp")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the web server")
    serve.add_argument("--host", default=ALLOWED_HOST)
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.host != ALLOWED_HOST:
        print(f"Only {ALLOWED_HOST} is allowed", file=sys.stderr)
        return 2
    uvicorn.run(create_app(), host=args.host, port=args.port, workers=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
