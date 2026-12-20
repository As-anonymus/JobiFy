#!/bin/bash
# Fill in the launchd template and write it to ~/Library/LaunchAgents. Does NOT load it.
set -euo pipefail
if [ "$#" -ne 3 ]; then
  echo "Usage: $0 OWNER_EMAIL PUBLIC_BASE_URL GOOGLE_CLIENT_ID" >&2
  exit 1
fi
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$DIR/.." && pwd)"
DEST="$HOME/Library/LaunchAgents/com.jobapp.server.plist"
PY="$REPO/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "Missing $PY. Run 'uv sync' in $REPO first (see docs/setup.md step 1)." >&2
  exit 1
fi
mkdir -p "$REPO/data/logs" "$HOME/Library/LaunchAgents"
"$PY" - "$REPO/ops/com.jobapp.server.plist" "$DEST" "$REPO" "$1" "$2" "$3" <<'PY'
import sys
from xml.sax.saxutils import escape
src, dest, repo, email, url, cid = sys.argv[1:]
text = open(src).read()
for key, val in {"__REPO__": repo, "__OWNER_EMAIL__": email,
                 "__PUBLIC_BASE_URL__": url, "__GOOGLE_CLIENT_ID__": cid}.items():
    text = text.replace(key, escape(val))
open(dest, "w").write(text)
PY
plutil -lint "$DEST"
echo "Wrote $DEST"
echo "If you are re-installing, unload it first:"
echo "  launchctl unload $DEST"
echo "Then start the service:"
echo "  launchctl load $DEST"
# Optional local AI: offered once, only when someone is at the terminal and Ollama isn't set up yet.
if [ -t 0 ] && ! command -v ollama >/dev/null 2>&1 && [ ! -d /Applications/Ollama.app ]; then
  read -r -p "Optional: set up the free local AI now (Ollama + about 3.6 GB of models)? [y/N] " a
  if [ "$a" = "y" ] || [ "$a" = "Y" ]; then "$DIR/setup-local-ai.sh"; else echo "Later: scripts/setup-local-ai.sh"; fi
fi
