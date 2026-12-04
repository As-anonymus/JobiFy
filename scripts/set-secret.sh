#!/bin/bash
# Store a secret in the macOS keychain (keyring service "jobapp"). Prompts without echo.
set -euo pipefail
case "${1:-}" in
  google_client_secret|session_secret) NAME="$1" ;;
  *)
    echo "Usage: $0 google_client_secret|session_secret" >&2
    exit 1
    ;;
esac
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$DIR/.." && pwd)"
PY="$REPO/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "Missing $PY. Run '~/Library/Python/3.13/bin/uv sync' in $REPO first (see docs/setup.md step 1)." >&2
  exit 1
fi
exec "$PY" -c '
import getpass, sys
import keyring
value = getpass.getpass()
if not value.strip():
    sys.exit("Empty value; nothing saved.")
keyring.set_password("jobapp", sys.argv[1], value)
' "$NAME"
