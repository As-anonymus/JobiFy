"""Start the packaged app the way a new computer would and see that it works. Run after build.py, or with the path
of an installed JobiFy program. Uses a throwaway data folder, its own port and no password store."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 8765


def get(path: str) -> bytes:
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=3) as r:
        return r.read()


def main() -> None:
    built = "JobiFy.app/Contents/MacOS/JobiFy" if sys.platform == "darwin" else "JobiFy/JobiFy.exe"
    program = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "dist" / built)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        note = Path(tmp) / "check.txt"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("JOBAPP_", "PYTHON", "VIRTUAL_ENV"))}
        env |= {"JOBAPP_DATA_DIR": str(Path(tmp) / "data"), "JOBIFY_CHECK_FILE": str(note)}
        code = subprocess.run([program, "--self-check"], env=env, timeout=120).returncode
        print("self-check:", code, note.read_text(encoding="utf-8").strip() if note.is_file() else "(no report)")
        if code:
            sys.exit("the packaged app is incomplete")
        env |= {"PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring", "JOBAPP_SCHEDULER_ENABLED": "false"}
        app = subprocess.Popen([program, "--no-browser", "--port", str(PORT)], env=env)
        try:
            health = None
            for _ in range(90):
                try:
                    health = json.loads(get("/api/health"))
                    break
                except OSError:
                    if app.poll() is not None:
                        break
                    time.sleep(1)
            if not health or health.get("version") != version:
                for f in (Path(tmp) / "data" / "logs").glob("*.log"):
                    print(f.read_text(encoding="utf-8")[-4000:])
                sys.exit(f"the packaged app did not start as {version}: {health}")
            if b"<div id=\"root\"" not in get("/"):
                sys.exit("the packaged app shows no screens")
            print("started:", health)
            if json.loads(get("/api/setup")) != {"mode": "pin", "needs_setup": True, "here": True}:
                sys.exit("a new install does not open its setup page")
        finally:
            app.terminate()
            app.wait(20)
        if len(sys.argv) > 2:
            check_update(Path(program), Path(sys.argv[2]).resolve(), version, Path(tmp), env)


def check_update(program: Path, installer: Path, version: str, tmp: Path, env: dict) -> None:
    """Update the installed app with its own installer, then with a version that will not come: it must go back."""
    mac = sys.platform == "darwin"
    app = program.parents[2] if mac else program.parent
    folder = tmp / "data" / "update"
    previous = folder / "previous" / app.name
    folder.mkdir(parents=True, exist_ok=True)
    if mac:
        subprocess.run(["ditto", str(app), str(previous)], check=True)
    else:
        shutil.copytree(app, previous)
    helper = previous / "Contents" / "MacOS" / "JobiFy" if mac else previous / "JobiFy.exe"
    for target, phase in ((version, "done"), ("99.0.0", "failed")):
        code = subprocess.run([str(helper), "--finish-update", "--pid", "0" if not mac else "999999", "--installer", str(installer),
                               "--app", str(app), "--target", target, "--port", str(PORT)], env=env, timeout=600).returncode
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        print("update to", target, "->", code, state["phase"], state["message"])
        if state["phase"] != phase or json.loads(get("/api/health"))["version"] != version:
            for f in (tmp / "data" / "logs").glob("*.log"):
                print(f.read_text(encoding="utf-8")[-6000:])
            sys.exit("the update did not end as it should")
        stop(mac)


def stop(mac: bool) -> None:
    """Close the app the update started (found by its port)."""
    if mac:
        pids = subprocess.run(["lsof", "-ti", f"tcp:{PORT}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()
        for pid in pids:
            os.kill(int(pid), 15)
    else:
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-NetTCPConnection -LocalPort {PORT} -State Listen | "
                        "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }"], check=True)
    for _ in range(40):
        try:
            get("/api/health")
        except OSError:
            return
        time.sleep(0.5)
    sys.exit("the app did not close")


if __name__ == "__main__":
    main()
