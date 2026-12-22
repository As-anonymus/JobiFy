"""Start the installed app when the owner signs in to the computer: a LaunchAgent on the Mac, the user's Run key on
Windows (the installer's "Start JobiFy when I sign in" writes the same one)."""
from __future__ import annotations

import plistlib
import sys
from pathlib import Path

LABEL = "com.jobify.app"
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "JobiFy"


def app_path(executable: str | None = None, platform: str = sys.platform) -> Path:
    """The installed app itself: JobiFy.app on the Mac, the program's folder on Windows."""
    exe = Path(executable or sys.executable)
    if platform == "darwin":
        return next((p for p in exe.parents if p.suffix == ".app"), exe.parent)
    return exe.parent


def misplaced(path: Path) -> bool:
    """Opened from the download itself (or macOS's temporary copy of it) instead of from Applications."""
    return str(path).startswith("/Volumes/") or "/AppTranslocation/" in str(path)


def _agent(home: Path | None = None) -> Path:
    return (home or Path.home()) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def enabled() -> bool:
    if sys.platform == "darwin":
        return _agent().is_file()
    if sys.platform.startswith("win"):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return bool(winreg.QueryValueEx(key, RUN_NAME)[0])
        except OSError:
            return False
    return False


def set_enabled(on: bool, app: Path | None = None) -> None:
    app = app or app_path()
    if sys.platform == "darwin":
        agent = _agent()
        if not on:
            agent.unlink(missing_ok=True)
            return
        agent.parent.mkdir(parents=True, exist_ok=True)
        # Not loaded now (that would start a second copy): macOS reads it at the next sign-in.
        agent.write_bytes(plistlib.dumps({
            "Label": LABEL, "RunAtLoad": True,
            "ProgramArguments": ["/usr/bin/open", "-g", str(app), "--args", "--no-browser"]}))
    elif sys.platform.startswith("win"):
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, f'"{app / "JobiFy.exe"}" --no-browser')
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
