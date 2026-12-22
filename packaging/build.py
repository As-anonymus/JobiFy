"""Build the installer for the computer this runs on: dist/JobiFy.dmg on a Mac, dist/JobiFy-Setup.exe on Windows.

Needs the built screens (frontend/dist) and `uv sync --group package`. Run: uv run python packaging/build.py"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def run(*cmd: str) -> None:
    print("+", *cmd, flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def mac() -> Path:
    # Signed for this build only ("ad hoc"): Apple Silicon runs nothing unsigned. Not a developer certificate.
    run("codesign", "--force", "--deep", "--sign", "-", "dist/JobiFy.app")
    run("codesign", "--verify", "--deep", "--strict", "dist/JobiFy.app")
    stage = DIST / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    run("ditto", "dist/JobiFy.app", "dist/dmg/JobiFy.app")
    (stage / "Applications").symlink_to("/Applications")
    run("hdiutil", "create", "-volname", "JobiFy", "-srcfolder", "dist/dmg", "-format", "UDZO", "-ov", "dist/JobiFy.dmg")
    shutil.rmtree(stage)
    return DIST / "JobiFy.dmg"


def windows(version: str) -> Path:
    iscc = shutil.which("iscc") or next((str(p) for v in ("ProgramFiles(x86)", "ProgramFiles") if os.environ.get(v)
                                         for p in Path(os.environ[v]).glob("Inno Setup*/ISCC.exe")), None)
    if iscc is None:
        sys.exit("Inno Setup 6 is needed: https://jrsoftware.org/isdl.php")
    run(iscc, f"/DVersion={version}", "packaging\\windows.iss")
    return DIST / "JobiFy-Setup.exe"


def main() -> None:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        sys.exit("Build the screens first: cd frontend && npm ci && npm run build")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "packaging/jobify.spec")
    made = mac() if sys.platform == "darwin" else windows(version)
    print(f"{made} ({made.stat().st_size / 1e6:.0f} MB), version {version}")


if __name__ == "__main__":
    main()
