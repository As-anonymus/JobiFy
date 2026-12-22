"""In-app updates: check the GitHub branch this copy was cloned from, and hand the update to a helper script.

The server never updates itself in place. `start()` checks it is safe (a clean git clone, nothing being submitted,
a background service that will start the app again), then launches scripts/update.sh (scripts\\windows\\update.ps1
on Windows) as a separate process. The helper backs up the database, fast-forwards the branch, reinstalls what
changed, rebuilds the screens beside the live ones, restarts the app and rolls back if the new version does not come
up healthy. It writes its progress to data/update/state.json, which `status()` reads back.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

PACKAGED = bool(getattr(sys, "frozen", False))  # the Mac app or the Windows install, not a copy of the code
REPO = Path(getattr(sys, "_MEIPASS", "")) if PACKAGED else Path(__file__).resolve().parents[2]
SERVICE_LABEL = "com.jobapp.server"
WINDOWS_TASK = "JobiFy"
WINDOWS_UPDATE_TASK = "JobiFy-Update"
ACTIVE_PHASES = {"starting", "fetching", "backup", "pulling", "installing", "building", "restarting", "checking",
                 "rolling_back"}
STALE_AFTER_SECONDS = 20 * 60  # a helper silent this long has died: stop holding the queue for it
GIT_TIMEOUT = 60
# Git for Windows' usual homes: the startup task may run JobiFy without Git on its PATH.
WINDOWS_GIT = (r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files (x86)\Git\cmd\git.exe")
CHANGES_SHOWN = 8

NO_GIT = ("JobiFy can't find Git, so it can't check for updates. Install Git (on Windows: winget install Git.Git), "
          "then restart JobiFy.")

Runner = Callable[[list[str]], subprocess.CompletedProcess]


def _version_of(pyproject_text: str) -> str | None:
    try:
        return tomllib.loads(pyproject_text).get("project", {}).get("version")
    except tomllib.TOMLDecodeError:
        return None


def default_branch(platform: str) -> str:
    """The GitHub branch a copy on this system follows: the Windows build lives on its own branch."""
    return "windows-support" if platform.startswith("win") else "main"


def _vtuple(v: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def changelog_since(text: str, current: str | None, limit: int = CHANGES_SHOWN) -> list[dict]:
    """The CHANGELOG sections newer than `current`, newest first: [{version, date, body}]."""
    out = []
    for m in re.finditer(r"^## \[(\d+\.\d+\.\d+)\](?: - (\S+))?\n(.*?)(?=^## \[|\Z)", text, re.M | re.S):
        version, date, body = m.group(1), m.group(2) or "", m.group(3).strip()
        if current and _vtuple(version) <= _vtuple(current):
            break
        out.append({"version": version, "date": date, "body": body})
        if len(out) >= limit:
            break
    return out


class Updater:
    def __init__(self, data_dir: Path, *, repo: Path = REPO, run: Runner | None = None,
                 platform: str = sys.platform, env: dict | None = None, which=shutil.which,
                 popen=subprocess.Popen, clock=time.time):
        self.repo = repo
        self.state_file = data_dir / "update" / "state.json"
        self.log_file = data_dir / "logs" / "update.log"
        self._run = run or (lambda a: subprocess.run(a, cwd=repo, capture_output=True, text=True, timeout=GIT_TIMEOUT))
        self.platform = platform
        self.env = os.environ if env is None else env
        self.which = which
        self.popen = popen
        self.clock = clock
        self.last_checked: str | None = None
        self.check_error: str | None = None
        self._exe: str | None = None  # the git that runs, once found

    # ---- git -------------------------------------------------------------------------------------------------
    def _git_candidates(self) -> list[str]:
        out = ["git"]
        if self.platform.startswith("win"):
            local = self.env.get("LOCALAPPDATA")
            out += [*WINDOWS_GIT, *([str(Path(local) / "Programs" / "Git" / "cmd" / "git.exe")] if local else [])]
        return out

    def git_exe(self) -> str | None:
        """The git command that runs here, or None (not installed, or not where JobiFy can find it)."""
        if self._exe is None:
            for exe in self._git_candidates():
                try:
                    if self._run([exe, "--version"]).returncode == 0:
                        self._exe = exe
                        break
                except (OSError, subprocess.TimeoutExpired):
                    continue
        return self._exe

    def _git(self, *args: str, strip: bool = True) -> str | None:
        exe = self.git_exe()
        if exe is None:
            return None
        try:
            r = self._run([exe, *args])
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0:
            return None
        return r.stdout.strip() if strip else r.stdout

    def fetch(self) -> bool:
        """Fetch from GitHub (the only network call), then link a copy whose branch follows nothing to its GitHub
        branch. Remembers when and whether it worked."""
        exe = self.git_exe()
        if exe is None:
            self.check_error = NO_GIT
            ok = False
        else:
            try:
                r = self._run([exe, "fetch", "--quiet", *([] if self._upstream() else ["origin"])])
                ok = r.returncode == 0
                self.check_error = None if ok else "Could not reach GitHub. Try again later."
            except (OSError, subprocess.TimeoutExpired):
                ok, self.check_error = False, "Could not reach GitHub. Try again later."
            if ok:
                self._link()
        self.last_checked = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        return ok

    def _upstream(self) -> str | None:
        return self._git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")

    def _link_target(self, branch: str) -> str | None:
        """origin's branch of the same name, else the system's default branch, if origin has it."""
        for name in dict.fromkeys((branch, default_branch(self.platform))):
            if self._git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}"):
                return f"origin/{name}"
        return None

    def _link(self) -> None:
        """A branch made locally (a fresh `git checkout -b`, or one Claude started) follows nothing, so the app
        could never see an update: set it to follow its GitHub branch, as `git clone` does for main."""
        branch = self._git("rev-parse", "--abbrev-ref", "HEAD")
        if self._upstream() or not branch or branch == "HEAD":
            return
        target = self._link_target(branch)
        if target:
            self._git("branch", f"--set-upstream-to={target}", branch)

    # ---- environment -----------------------------------------------------------------------------------------
    def supervised(self) -> bool:
        """Will something start the app again after the helper stops it?"""
        if self.platform == "darwin":
            return self.env.get("XPC_SERVICE_NAME") == SERVICE_LABEL
        if self.platform.startswith("win"):
            try:
                r = self._run(["schtasks", "/query", "/tn", WINDOWS_TASK])
                return r.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                return False
        return False

    def node_ok(self) -> bool:
        if self.which("npm"):
            return True
        if self.platform.startswith("win"):
            homes = [Path(self.env.get(v, "")) / "nodejs" for v in ("ProgramFiles", "ProgramFiles(x86)") if self.env.get(v)]
            return any((p / "npm.cmd").exists() for p in [*homes, Path(r"C:\Program Files\nodejs")])
        home = Path(self.env.get("HOME", "~")).expanduser()
        return any((p / "npm").exists() for p in (home / ".local/node/bin", Path("/opt/homebrew/bin"),
                                                   Path("/usr/local/bin")))

    def helper(self) -> list[str]:
        return ["/bin/bash", str(self.repo / "scripts" / "update.sh"), "--from-app"]

    # ---- state -----------------------------------------------------------------------------------------------
    def state(self) -> dict | None:
        try:
            return json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            return None

    def busy(self) -> bool:
        """An update is under way: new applications wait so a restart never cuts one off."""
        st = self.state()
        if not st or st.get("phase") not in ACTIVE_PHASES:
            return False
        try:
            age = self.clock() - self.state_file.stat().st_mtime
        except OSError:
            return False
        return age < STALE_AFTER_SECONDS

    def _write_state(self, **fields) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        fields["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(fields))
        tmp.replace(self.state_file)

    def status_version(self) -> str | None:
        return _version_of(self._read(self.repo / "pyproject.toml"))

    # ---- status ----------------------------------------------------------------------------------------------
    def status(self) -> dict:
        current = _version_of(self._read(self.repo / "pyproject.toml"))
        out = {"current_version": current, "mode": "git", "branch": None, "latest_version": None, "behind": 0,
               "available": False, "changes": [], "dirty": [], "supervised": self.supervised(),
               "node_ok": self.node_ok(), "last_checked": self.last_checked, "check_error": self.check_error,
               "can_update": False, "blocked": None, "state": self.state(), "busy": self.busy()}
        if not (self.repo / ".git").exists():
            if PACKAGED:
                out["mode"] = "app"
                out["blocked"] = "To update, download the new JobiFy from its GitHub releases page and install it over this one."
                return out
            out["mode"] = "zip"
            out["blocked"] = "This copy was downloaded as a ZIP, so it can't update itself. Install it with git clone."
            return out
        if self.git_exe() is None:
            out["mode"] = "nogit"
            out["blocked"] = NO_GIT
            return out
        branch = self._git("rev-parse", "--abbrev-ref", "HEAD")
        upstream = self._upstream()
        out["branch"] = branch
        if not upstream:
            home = default_branch(self.platform)
            if "origin" not in (self._git("remote") or "").split():
                out["mode"] = "direct"
                out["blocked"] = "This copy isn't linked to a GitHub branch, so it is updated directly."
            elif not branch or branch == "HEAD":
                out["mode"] = "unlinked"
                out["blocked"] = (f"This copy is on a single commit, not a branch, so it can't follow GitHub. "
                                  f"In the JobiFy folder run: git checkout {home}")
            else:
                target = self._link_target(branch)
                out["mode"] = "unlinked"
                out["blocked"] = (f"This copy's branch ({branch}) isn't linked to GitHub yet. Tap Check now to link it "
                                  f"to {target}." if target else
                                  f"This copy's branch ({branch}) isn't linked to GitHub. In the JobiFy folder run: "
                                  f"git branch --set-upstream-to=origin/{home}")
            return out
        behind = self._git("rev-list", "--count", "HEAD..@{u}")
        out["behind"] = int(behind) if behind and behind.isdigit() else 0
        latest = _version_of(self._git("show", "@{u}:pyproject.toml") or "")
        out["latest_version"] = latest or current
        out["available"] = out["behind"] > 0
        if out["available"]:
            out["changes"] = changelog_since(self._git("show", "@{u}:CHANGELOG.md") or "", current)
        dirty = self._git("status", "--porcelain", "--untracked-files=no", strip=False)
        out["dirty"] = [line[3:] for line in (dirty or "").splitlines() if line.strip()][:20]
        out["blocked"] = self._blocked(out)
        out["can_update"] = out["available"] and out["blocked"] is None
        return out

    def _blocked(self, s: dict) -> str | None:
        if s["busy"]:
            return "An update is already running."
        if s["dirty"]:
            return "This copy has local edits, so updating could overwrite them."
        if s["behind"] and self._git("merge-base", "--is-ancestor", "HEAD", "@{u}") is None:
            return "This copy has its own commits, so the update can't be applied on top. Update it by hand."
        if not s["node_ok"]:
            return "Node.js isn't installed, so the screens can't be rebuilt."
        if not s["supervised"]:
            return ("The app isn't running as the background service, so nothing would start it again after "
                    "the update. Install the service (see the README), or update by hand.")
        return None

    @staticmethod
    def _read(p: Path) -> str:
        try:
            return p.read_text()
        except OSError:
            return ""

    # ---- start -----------------------------------------------------------------------------------------------
    def start(self, health_url: str) -> dict:
        """Launch the helper. Raises UpdateRefused with a reason the owner can read."""
        s = self.status()
        if not s["can_update"]:
            raise UpdateRefused(s["blocked"] or "Already up to date.")
        self._write_state(phase="starting", from_version=s["current_version"], to_version=s["latest_version"],
                          message="Starting the update")
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        if self.platform.startswith("win"):
            # The server's startup task may not let a child outlive it, so the helper runs as its own one-off task.
            script = self.repo / "scripts" / "windows" / "update.ps1"
            cmd = (f'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script}" '
                   f'-FromApp -HealthUrl {health_url}')
            for args in (["schtasks", "/create", "/tn", WINDOWS_UPDATE_TASK, "/sc", "once", "/st", "23:59",
                          "/tr", cmd, "/f"], ["schtasks", "/run", "/tn", WINDOWS_UPDATE_TASK]):
                r = self._run(args)
                if r.returncode != 0:
                    self._write_state(phase="failed", message="Could not start the update helper.")
                    raise UpdateRefused("Could not start the update helper (Task Scheduler refused).")
            return self.state() or {}
        env = {**self.env, "JOBAPP_HEALTH_URL": health_url}
        with open(self.log_file, "a") as logf:
            # A new session: launchd stops the server's process group on restart, and this must outlive it.
            self.popen(self.helper(), cwd=self.repo, env=env, stdin=subprocess.DEVNULL, stdout=logf,
                       stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
        return self.state() or {}


class UpdateRefused(Exception):
    pass
