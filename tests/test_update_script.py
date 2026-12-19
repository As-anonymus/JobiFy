"""scripts/update.sh end to end on a throwaway clone: a fake app server answers /api/health with the version it
started with; the restart command restarts it. One update succeeds, one never starts and is rolled back."""
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update.sh"
pytestmark = pytest.mark.skipif(sys.platform.startswith("win") or not shutil.which("bash"), reason="bash helper")

SERVER = r'''
import http.server, json, re, sys
version = re.search(r'version = "(.*)"', open("pyproject.toml").read()).group(1)
if open("broken.txt").read().strip() == "yes":
    version = "old-code-still-running"
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"ok": True, "version": version}, separators=(",", ":")).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                   capture_output=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def setup(tmp_path):
    origin, seed, local = tmp_path / "origin.git", tmp_path / "seed", tmp_path / "local"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "scripts").mkdir()
    shutil.copy(SCRIPT, seed / "scripts" / "update.sh")
    (seed / "server.py").write_text(SERVER)
    (seed / "broken.txt").write_text("no\n")
    (seed / ".gitignore").write_text("data/\n.venv/\nserver.pid\n")
    (seed / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.0.0"\n')
    git(seed, "add", ".")
    git(seed, "commit", "-qm", "1.0.0")
    git(seed, "remote", "add", "origin", str(origin))
    git(seed, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(origin), str(local)], check=True)
    venv = local / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text(f'#!/bin/sh\n[ "$1" = "-m" ] && exit 0\nexec {sys.executable} "$@"\n')
    (venv / "python").chmod(0o755)
    (local / "data").mkdir()
    import sqlite3
    sqlite3.connect(local / "data" / "jobapp.db").execute("create table t(x)").connection.commit()
    port = free_port()
    restart = (f'[ -f server.pid ] && kill $(cat server.pid) 2>/dev/null; sleep 0.3; '
               f'nohup {sys.executable} server.py {port} >/dev/null 2>&1 & echo $! > server.pid')
    env = {**os.environ, "JOBAPP_HEALTH_URL": f"http://127.0.0.1:{port}/", "JOBAPP_RESTART_CMD": restart,
           "JOBAPP_HEALTH_WAIT": "9"}
    subprocess.run(["sh", "-c", restart], cwd=local, check=True)
    yield seed, local, env
    subprocess.run(["sh", "-c", "[ -f server.pid ] && kill $(cat server.pid)"], cwd=local)


def release(seed, v, broken="no"):
    (seed / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{v}"\n')
    (seed / "broken.txt").write_text(broken + "\n")
    git(seed, "commit", "-qam", v)
    git(seed, "push", "-q", "origin", "main")


def run(local, env):
    r = subprocess.run(["bash", "scripts/update.sh", "--from-app"], cwd=local, env=env, capture_output=True,
                       text=True, timeout=120)
    return r, json.loads((local / "data" / "update" / "state.json").read_text())


def head(local):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=local, capture_output=True, text=True).stdout.strip()


def test_update_pulls_restarts_and_confirms_the_new_version(setup):
    seed, local, env = setup
    release(seed, "1.1.0")
    r, st = run(local, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert st["phase"] == "done" and st["from_version"] == "1.0.0" and st["to_version"] == "1.1.0"
    assert 'version = "1.1.0"' in (local / "pyproject.toml").read_text()
    assert list((local / "data" / "backups").glob("jobapp-*-before-1.1.0.db"))


def test_a_version_that_does_not_start_is_rolled_back(setup):
    seed, local, env = setup
    before = head(local)
    release(seed, "1.1.0", broken="yes")
    r, st = run(local, env)
    assert r.returncode == 1
    assert st["phase"] == "rolled_back" and "back on 1.0.0" in st["message"]
    assert head(local) == before and 'version = "1.0.0"' in (local / "pyproject.toml").read_text()


def test_local_edits_stop_the_update_before_anything_changes(setup):
    seed, local, env = setup
    before = head(local)
    release(seed, "1.1.0")
    (local / "server.py").write_text("# my edit\n" + SERVER)
    r, st = run(local, env)
    assert r.returncode == 1 and st["phase"] == "failed" and "local edits" in st["message"]
    assert head(local) == before
