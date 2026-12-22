import plistlib
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent


def test_serve_refuses_public_host(monkeypatch, capsys):
    from jobapp.__main__ import main

    called = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: called.append((a, k)))
    assert main(["serve", "--host", "0.0.0.0"]) == 2
    assert "Only 127.0.0.1 is allowed" in capsys.readouterr().err
    assert called == []


def test_serve_passes_host_and_port(monkeypatch):
    import jobapp.__main__ as m

    app = object()
    monkeypatch.setattr(m, "create_app", lambda: app)
    called = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: called.append((a, k)))
    assert m.main(["serve", "--port", "9001"]) == 0
    (args, kw), = called
    assert args == (app,) and kw.pop("log_config")["root"]["handlers"] == ["app"]
    assert kw == {"host": "127.0.0.1", "port": 9001, "workers": 1}


def test_serve_defaults(monkeypatch):
    import jobapp.__main__ as m

    monkeypatch.setattr(m, "create_app", lambda: "app")
    called = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: called.append((a, k)))
    assert m.main(["serve"]) == 0
    assert called[0][1]["port"] == 8000


def test_the_background_service_logs_to_a_dated_file(monkeypatch, tmp_path):
    import sys

    import jobapp.__main__ as m

    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setenv("JOBAPP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("XPC_SERVICE_NAME", "com.jobapp.server")
    monkeypatch.setattr(m, "create_app", lambda: "app")
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: print("running"))
    assert m.main(["serve"]) == 0
    sys.stdout.close()
    (written,) = (tmp_path / "logs").glob("server-*.log")
    assert written.read_text() == "running\n"


def test_plist_template():
    plist = plistlib.loads((ROOT / "ops/com.jobapp.server.plist").read_bytes())
    assert plist["Label"] == "com.jobapp.server"
    assert plist["ProgramArguments"][0] == "/usr/bin/caffeinate"
    assert plist["ProgramArguments"][-3:] == ["-m", "jobapp", "serve"]
    assert plist["WorkingDirectory"] == "__REPO__"
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] is True
    env = plist["EnvironmentVariables"]
    for key in ("JOBAPP_OWNER_EMAIL", "JOBAPP_PUBLIC_BASE_URL", "JOBAPP_GOOGLE_CLIENT_ID", "PATH"):
        assert key in env
    assert env["PYTHONUNBUFFERED"] == "1"  # logs reach the files promptly
    assert plist["ThrottleInterval"] == 30  # no tight crash-restart loop
    assert plist["StandardOutPath"].endswith("data/logs/server.out.log")
    assert plist["StandardErrorPath"].endswith("data/logs/server.err.log")


def test_module_runs_from_any_directory_without_pythonpath(tmp_path):
    """The service runs `.venv/bin/python -m jobapp` with no PYTHONPATH, so jobapp must be installed."""
    import subprocess
    import sys

    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    r = subprocess.run([sys.executable, "-m", "jobapp", "--help"], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "serve" in r.stdout
