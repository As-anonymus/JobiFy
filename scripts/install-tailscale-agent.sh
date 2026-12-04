#!/bin/bash
# Write the launchd agent for the user-only tailscaled to ~/Library/LaunchAgents. Does NOT load it.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$DIR/.." && pwd)"
DEST="$HOME/Library/LaunchAgents/com.jobapp.tailscaled.plist"
if [ ! -x "$HOME/.local/bin/tailscaled" ]; then
  echo "Missing ~/.local/bin/tailscaled. Build it first (see docs/setup.md §3b)." >&2
  exit 1
fi
mkdir -p "$HOME/.local/state/tailscale" "$HOME/Library/LaunchAgents"
sed "s#__HOME__#$HOME#g" "$REPO/ops/com.jobapp.tailscaled.plist" > "$DEST"
plutil -lint "$DEST"
echo "Wrote $DEST"
echo "Start it with:  launchctl load $DEST"
