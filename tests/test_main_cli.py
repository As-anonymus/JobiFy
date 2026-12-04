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
    assert called == [((app,), {"host": "127.0.0.1", "port": 9001, "workers": 1})]


def test_serve_defaults(monkeypatch):
    import jobapp.__main__ as m

    monkeypatch.setattr(m, "create_app", lambda: "app")
    called = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: called.append((a, k)))
    assert m.main(["serve"]) == 0
    assert called[0][1]["port"] == 8000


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
    assert plist["StandardOutPath"].endswith("data/logs/server.out.log")
    assert plist["StandardErrorPath"].endswith("data/logs/server.err.log")
