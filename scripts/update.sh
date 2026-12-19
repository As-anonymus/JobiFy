#!/bin/bash
# Update JobiFy to the latest version of the branch it was cloned from, then restart it.
#
#   git pull && scripts/update.sh     the first time (or any time by hand)
#   Profile > App updates             afterwards: the app runs this script itself (--from-app)
#
# Steps: refuse local edits, back up the database, fast-forward the branch, reinstall Python packages if they
# changed, rebuild the screens beside the live ones and swap them in, restart the background service, and wait for
# the new version to answer. If it does not come up healthy, everything goes back to the previous version.
# Progress goes to data/update/state.json (read by the app) and data/logs/update.log.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$DIR/.." && pwd)"
cd "$REPO" || exit 1
FROM_APP=0
[ "${1:-}" = "--from-app" ] && FROM_APP=1
HEALTH_URL="${JOBAPP_HEALTH_URL:-http://127.0.0.1:8000/api/health}"
HEALTH_WAIT="${JOBAPP_HEALTH_WAIT:-90}"
LABEL="com.jobapp.server"
STATE="$REPO/data/update/state.json"
PY="$REPO/.venv/bin/python"
mkdir -p "$REPO/data/update" "$REPO/data/backups" "$REPO/data/logs"
export PATH="$HOME/.local/bin:$HOME/.local/node/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

FROM_V=""; TO_V=""; OLD=""; NEW=""
version() { sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1; }
say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
state() {  # state PHASE MESSAGE  (messages are fixed text from this script: no quotes to escape)
  local now; now="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  printf '{"phase": "%s", "message": "%s", "from_version": "%s", "to_version": "%s", "updated_at": "%s"}\n' \
    "$1" "$2" "$FROM_V" "$TO_V" "$now" > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
  say "[$1] $2"
}
fail() { state failed "$1"; exit 1; }

healthy() {  # healthy VERSION: the server answers and runs that version
  local i=0 body
  while [ "$i" -lt "$HEALTH_WAIT" ]; do
    body="$(curl -fsS --max-time 3 "$HEALTH_URL" 2>/dev/null)" || body=""
    case "$body" in *"\"version\":\"$1\""*|*"\"version\": \"$1\""*) return 0 ;; esac
    sleep 3; i=$((i + 3))
  done
  return 1
}

restart() {
  if [ -n "${JOBAPP_RESTART_CMD:-}" ]; then
    sh -c "$JOBAPP_RESTART_CMD"
  elif launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    launchctl kickstart -k "gui/$(id -u)/$LABEL"
  else
    return 2
  fi
}

deps() {  # reinstall Python packages
  if command -v uv >/dev/null 2>&1 && [ -f uv.lock ]; then
    uv sync --frozen --quiet
  else
    "$PY" -m pip install --quiet -e .
  fi
}

build() {  # build the screens into frontend/dist-next, then swap: the live screens stay up while it builds
  ( cd frontend || exit 1
    if [ ! -d node_modules ] || [ "${1:-}" = "lock" ]; then npm ci --no-audit --no-fund || exit 1; fi
    rm -rf dist-next
    npx tsc -b && npx vite build --outDir dist-next --emptyOutDir ) || return 1
  rm -rf frontend/dist-prev
  [ -d frontend/dist ] && mv frontend/dist frontend/dist-prev
  mv frontend/dist-next frontend/dist
}

changed() {  # changed PATH...: did any of these change between OLD and NEW?
  [ "$OLD" = "$NEW" ] && return 0  # run by hand after a pull: rebuild everything
  ! git diff --quiet "$OLD" "$NEW" -- "$@"
}

rollback() {
  state rolling_back "$1 Going back to $FROM_V."
  git reset --quiet --hard "$OLD"
  if [ -d frontend/dist-prev ]; then rm -rf frontend/dist && mv frontend/dist-prev frontend/dist; fi
  if changed pyproject.toml uv.lock; then deps; fi
  restart
  if healthy "$FROM_V"; then
    state rolled_back "$1 JobiFy is back on $FROM_V."
  else
    state failed "$1 Going back to $FROM_V did not start either. Check data/logs/update.log."
  fi
  exit 1
}

FROM_V="$(version)"
TO_V="$FROM_V"
state fetching "Checking GitHub"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  fail "This copy has local edits. Commit or undo them, then try again."
fi
git rev-parse --abbrev-ref --symbolic-full-name '@{u}' >/dev/null 2>&1 || fail "This copy is not linked to a GitHub branch."
git fetch --quiet || fail "Could not reach GitHub."
git merge-base --is-ancestor HEAD '@{u}' || fail "This copy has its own commits, so the update cannot be applied on top."

OLD="$(git rev-parse HEAD)"
if [ "$FROM_APP" = 0 ] && git rev-parse -q --verify ORIG_HEAD >/dev/null && \
   git merge-base --is-ancestor ORIG_HEAD HEAD; then
  OLD="$(git rev-parse ORIG_HEAD)"  # by hand right after 'git pull': compare with what was there before
fi
NEW="$(git rev-parse '@{u}')"
TO_V="$(git show '@{u}:pyproject.toml' | sed -n 's/^version = "\(.*\)"/\1/p' | head -1)"

rm -rf frontend/dist-next frontend/dist-prev  # leftovers from an earlier run must never be "rolled back" to
state backup "Backing up your data"
if [ -f data/jobapp.db ]; then
  "$PY" - "data/jobapp.db" "data/backups/jobapp-$(date '+%Y%m%d-%H%M')-before-$TO_V.db" <<'PY' || fail "Could not back up the database."
import sqlite3, sys
src, dst = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PY
fi

state pulling "Downloading $TO_V"
git merge --quiet --ff-only '@{u}' || fail "Could not apply the update."

if changed pyproject.toml uv.lock; then
  state installing "Installing Python packages"
  deps || rollback "Installing Python packages failed."
fi
if changed frontend; then
  state building "Building the screens"
  LOCK=""; changed frontend/package-lock.json && LOCK=lock
  build $LOCK || rollback "Building the screens failed."
fi

state restarting "Restarting JobiFy"
restart
case $? in
  0) ;;
  2) state done_restart_needed "Updated to $TO_V. Start JobiFy again to use it (it is not running as the background service)."
     exit 0 ;;
  *) rollback "Restarting failed." ;;
esac
state checking "Waiting for $TO_V to start"
if healthy "$TO_V"; then
  rm -rf frontend/dist-prev
  state done "Updated to $TO_V."
  exit 0
fi
rollback "$TO_V did not start."
