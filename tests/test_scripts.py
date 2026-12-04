import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _copy_script(tmp_path, with_venv):
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / "set-secret.sh"
    shutil.copy(ROOT / "scripts" / "set-secret.sh", script)
    if with_venv:
        py = tmp_path / ".venv" / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.write_text(f'#!/bin/bash\nexec "{sys.executable}" "$@"\n')
        py.chmod(0o755)
    return script


def _run(script, stdin=""):
    # The "fail" keyring backend raises on any write, so this can never touch the real keychain.
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"],
           "PYTHON_KEYRING_BACKEND": "keyring.backends.fail.Keyring"}
    return subprocess.run(["/bin/bash", str(script), "session_secret"], input=stdin, env=env,
                          capture_output=True, text=True, timeout=60, start_new_session=True)


def test_set_secret_rejects_empty_value(tmp_path):
    r = _run(_copy_script(tmp_path, with_venv=True), stdin="\n")
    assert r.returncode == 1
    assert "Empty value; nothing saved." in r.stderr
    assert "Traceback" not in r.stderr


def test_set_secret_explains_missing_venv(tmp_path):
    r = _run(_copy_script(tmp_path, with_venv=False))
    assert r.returncode == 1
    assert ".venv/bin/python" in r.stderr and "uv sync" in r.stderr
