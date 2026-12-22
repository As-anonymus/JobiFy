"""Updates of the installed app, only ever when the owner asks: download the newest JobiFy from its GitHub download
page, check it, close, install, start again, and go back to the previous version if the new one doesn't start.

A running program can't replace itself, so a copy of the current app (which is also the way back) does the installing:
`JobiFy --finish-update ...` runs `finish()` from there."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx

from jobapp.login_item import app_path, misplaced
from jobapp.updater import ACTIVE_PHASES, Updater, UpdateRefused, _version_of, _vtuple, changelog_since

log = logging.getLogger(__name__)
REPO_NAME = "As-anonymus/JobiFy"
RELEASE_API = f"https://api.github.com/repos/{REPO_NAME}/releases/tags/installer"
CHANGELOG_URL = f"https://raw.githubusercontent.com/{REPO_NAME}/installer/CHANGELOG.md"
DOWNLOADS = f"https://github.com/{REPO_NAME}/releases/download/installer"
PAGE = f"https://github.com/{REPO_NAME}/releases/tag/installer"
MAX_BYTES = 500 * 1024 * 1024
BY_HAND = "Install it by hand from the download page; your data stays."
CLOSE_TIMEOUT_S, START_TIMEOUT_S = 90, 120


class AppUpdater(Updater):
    """The same answers as Updater gives a copy run from the code, for the installed app."""

    def __init__(self, data_dir: Path, *, app: Path | None = None, http: Callable[[], httpx.Client] | None = None,
                 quit_app: Callable[[], None] = lambda: None, idle: Callable[[], bool] = lambda: True, **kw):
        super().__init__(data_dir, **kw)
        self.data_dir = data_dir
        self.app = app or app_path()
        self.folder = data_dir / "update"
        self.quit_app, self.idle = quit_app, idle
        self._http = http or (lambda: httpx.Client(timeout=30, follow_redirects=True))
        self.latest: str | None = None
        self.changes: list[dict] = []
        self.file = "JobiFy.dmg" if self.platform == "darwin" else "JobiFy-Setup.exe"

    # ---- status ----------------------------------------------------------------------------------------------
    def fetch(self) -> bool:
        ok = False
        try:
            with self._http() as http:
                r = http.get(RELEASE_API, headers={"Accept": "application/vnd.github+json"})
                r.raise_for_status()
                version = re.search(r"\b(\d+\.\d+\.\d+)\b", r.json().get("name") or "")
                if version is None:
                    raise ValueError("no version on the download page")
                self.latest = version.group(1)
                notes = http.get(CHANGELOG_URL)
                self.changes = changelog_since(notes.text, self.status_version()) if notes.is_success else []
            ok, self.check_error = True, None
        except (httpx.HTTPError, ValueError, AttributeError):
            self.check_error = "Could not reach GitHub. Try again later."
        self.last_checked = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        if not self.busy():
            self._tidy()
        return ok

    def _tidy(self) -> None:
        """What a finished update leaves behind: the download and the copy that installed it."""
        for name in ("previous", "download"):
            shutil.rmtree(self.folder / name, ignore_errors=True)

    def status(self) -> dict:
        current, busy = self.status_version(), self.busy()
        available = bool(self.latest and current and _vtuple(self.latest) > _vtuple(current))
        blocked = "An update is already running." if busy else self._misplaced()
        return {"current_version": current, "mode": "app", "branch": None, "latest_version": self.latest or current,
                "behind": int(available), "available": available, "changes": self.changes if available else [],
                "dirty": [], "supervised": True, "node_ok": True, "last_checked": self.last_checked,
                "check_error": self.check_error, "can_update": available and blocked is None, "blocked": blocked,
                "state": self.state(), "busy": busy}

    def _misplaced(self) -> str | None:
        if self.platform == "darwin" and misplaced(self.app):
            return "Drag JobiFy to Applications and open it from there; then it can update itself."
        if not os.access(self.app.parent, os.W_OK) or not os.access(self.app, os.W_OK):
            return f"JobiFy can't change its own folder on this computer. {BY_HAND}"
        return None

    # ---- the update ------------------------------------------------------------------------------------------
    def start(self, health_url: str) -> dict:
        s = self.status()
        if not s["can_update"]:
            raise UpdateRefused(s["blocked"] or "Already up to date.")
        self._write_state(phase="starting", from_version=s["current_version"], to_version=s["latest_version"],
                          message="Starting the update")
        port = httpx.URL(health_url).port or 8000
        threading.Thread(target=self._work, args=(s["current_version"], s["latest_version"], port), daemon=True).start()
        return self.state() or {}

    def _work(self, current: str, target: str, port: int) -> None:
        def say(phase: str, message: str) -> None:
            self._write_state(phase=phase, from_version=current, to_version=target, message=message)

        try:
            self._tidy()
            say("fetching", f"Downloading JobiFy {target}")
            installer = self._download()
            say("backup", "Backing up your data")
            self._backup(target)
            previous = self.folder / "previous" / self.app.name
            copy_app(self.app, previous, self.platform)
            if not self.idle():
                raise UpdateRefused("An application is being sent. Try again when it's done.")
            say("restarting", "Closing JobiFy to install the update")
            self._hand_over(installer, previous, target, port)
        except UpdateRefused as exc:
            say("failed", str(exc))
        except Exception as exc:
            log.warning("update failed: %s", type(exc).__name__)
            say("failed", f"The update didn't work, and nothing was changed. {BY_HAND}")
        else:
            self.quit_app()

    def _download(self) -> Path:
        """The installer, and only if it is the file the download page's checksums name."""
        folder = self.folder / "download"
        folder.mkdir(parents=True, exist_ok=True)
        path, digest, size = folder / self.file, hashlib.sha256(), 0
        try:
            with self._http() as http:
                sums = http.get(f"{DOWNLOADS}/SHA256SUMS.txt")
                sums.raise_for_status()
                want = next((line.split()[0].lower() for line in sums.text.splitlines()
                             if line.split()[1:] in ([self.file], [f"*{self.file}"])), None)
                with http.stream("GET", f"{DOWNLOADS}/{self.file}") as r, open(path, "wb") as f:
                    r.raise_for_status()
                    for chunk in r.iter_bytes(1 << 20):
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise UpdateRefused(f"The download is larger than it should be. {BY_HAND}")
                        digest.update(chunk)
                        f.write(chunk)
        except httpx.HTTPError:
            raise UpdateRefused("The download was cut off. Nothing was changed; try again later.") from None
        if want is None or digest.hexdigest() != want:
            path.unlink(missing_ok=True)
            raise UpdateRefused("The downloaded file didn't match its checksum, so it wasn't installed. Try again in a few minutes.")
        return path

    def _backup(self, target: str) -> None:
        db = self.data_dir / "jobapp.db"
        if not db.is_file():
            return
        out = self.data_dir / "backups" / f"jobapp-before-{target}.db"
        out.parent.mkdir(parents=True, exist_ok=True)
        source, copy = sqlite3.connect(db), sqlite3.connect(out)
        try:
            source.backup(copy)
        finally:
            source.close()
            copy.close()

    def _hand_over(self, installer: Path, previous: Path, target: str, port: int) -> None:
        self.popen([str(program(previous, self.platform)), "--finish-update", "--pid", str(os.getpid()),
                    "--installer", str(installer), "--app", str(self.app), "--target", target, "--port", str(port)],
                   env=clean_env(), cwd=str(self.folder), **detached(self.platform))


def program(app: Path, platform: str = sys.platform) -> Path:
    return app / "Contents" / "MacOS" / "JobiFy" if platform == "darwin" else app / "JobiFy.exe"


def clean_env() -> dict:
    return {**os.environ, "JOBAPP_DATA_DIR": os.environ.get("JOBAPP_DATA_DIR", ""), "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def detached(platform: str = sys.platform) -> dict:
    """Started so that it outlives the app that starts it."""
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if platform.startswith("win"):
        return {**quiet, "creationflags": 0x00000008 | 0x00000200}  # DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP
    return {**quiet, "start_new_session": True}


def copy_app(source: Path, target: Path, platform: str = sys.platform) -> None:
    shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    if platform == "darwin":  # keeps the links and the signature
        subprocess.run(["/usr/bin/ditto", str(source), str(target)], check=True, timeout=300)
    else:
        shutil.copytree(source, target)


# ---- in the copy: `JobiFy --finish-update` ---------------------------------------------------------------------
def install_mac(installer: Path, app: Path) -> None:
    """Put the app from the disk image in place of `app`. The old one is moved aside first, and back on any error."""
    mount = installer.parent / "mount"
    mount.mkdir(exist_ok=True)
    new, old = app.with_name(".JobiFy-new.app"), app.with_name(".JobiFy-old.app")
    subprocess.run(["/usr/bin/hdiutil", "attach", str(installer), "-nobrowse", "-readonly", "-mountpoint", str(mount)],
                   check=True, capture_output=True, timeout=300)
    try:
        copy_app(mount / "JobiFy.app", new, "darwin")
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", str(mount), "-force"], capture_output=True, timeout=120)
    try:
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(new)], check=True,
                       capture_output=True, timeout=120)
        shutil.rmtree(old, ignore_errors=True)
        os.rename(app, old)
        try:
            os.rename(new, app)
        except OSError:
            os.rename(old, app)
            raise
    finally:
        shutil.rmtree(new, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)


def install_windows(installer: Path, app: Path) -> None:
    subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/MERGETASKS=!startup,!desktopicon",
                    f"/DIR={app}"], check=True, timeout=600)


def put_back(previous: Path, app: Path) -> None:
    if sys.platform == "darwin":
        shutil.rmtree(app, ignore_errors=True)
        copy_app(previous, app)
    else:  # over it, so the uninstaller stays
        shutil.rmtree(app / "_internal", ignore_errors=True)
        shutil.copytree(previous, app, dirs_exist_ok=True)


def running_version(port: int) -> str | None:
    import json

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
            return json.loads(r.read(500)).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def _gone(pid: int, port: int, timeout_s: float) -> bool:
    """The app has closed: its process ended and nothing answers for it any more."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if running_version(port) is None and not _alive(pid):
            return True
        time.sleep(0.5)
    return False


def _alive(pid: int) -> bool:
    if sys.platform.startswith("win"):
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _launch(app: Path, port: int) -> subprocess.Popen:
    return subprocess.Popen([str(program(app)), "--no-browser", "--port", str(port)], env=clean_env(),
                            cwd=str(app.parent), **detached())


def _answers(process: subprocess.Popen, port: int, version: str | None, timeout_s: float) -> bool:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end and process.poll() is None:
        now = running_version(port)
        if now is not None:
            return version is None or now == version
        time.sleep(1)
    return False


def finish(pid: int, installer: Path, app: Path, previous: Path, target: str, port: int, data_dir: Path, *,
           install: Callable[[Path, Path], None] | None = None, start_timeout_s: float = START_TIMEOUT_S) -> bool:
    """Install once the app has closed and start it; on any problem the previous version comes back and runs."""
    up = Updater(data_dir)
    before = (up.state() or {}).get("from_version")

    def say(phase: str, message: str) -> None:
        up._write_state(phase=phase, from_version=before, to_version=target, message=message)

    if not _gone(pid, port, CLOSE_TIMEOUT_S):
        say("failed", "JobiFy didn't close, so nothing was changed. Quit it and try the update again.")
        return False
    install = install or (install_mac if sys.platform == "darwin" else install_windows)
    process = None
    try:
        say("installing", f"Installing JobiFy {target}")
        install(installer, app)
        say("checking", "Starting the new version")
        process = _launch(app, port)
        if _answers(process, port, target, start_timeout_s):
            say("done", f"Updated to {target}.")
            return True
        reason = f"JobiFy {target} didn't start"
    except Exception as exc:
        log.warning("installing the update failed: %s: %s", type(exc).__name__, exc)
        reason = f"JobiFy {target} couldn't be installed"
    say("rolling_back", "Going back to the previous version")
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(30)
    try:
        put_back(previous, app)
    except OSError as exc:
        log.warning("putting the previous version back failed: %s", exc)
    ok = _answers(_launch(app, port), port, None, start_timeout_s)
    say("failed", f"{reason}, so {'the previous version is back' if ok else 'please install JobiFy again'}. {BY_HAND}")
    return False


__all__ = ["ACTIVE_PHASES", "PAGE", "AppUpdater", "finish", "_version_of"]
