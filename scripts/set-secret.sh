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
exec "$DIR/../.venv/bin/python" -c "import keyring,getpass,sys; keyring.set_password('jobapp', sys.argv[1], getpass.getpass())" "$NAME"
