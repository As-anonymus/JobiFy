"""The serve command's Windows helpers: settings from a file, logs to files, and keep-awake."""
import os
import sys

from jobapp import __main__ as cli


def test_env_file_sets_only_app_settings_and_never_overrides(tmp_path, monkeypatch):
    f = tmp_path / "server.env"
    f.write_text('# comment\nJOBAPP_OWNER_EMAIL=me@example.com\nJOBAPP_PUBLIC_BASE_URL="https://pc.ts.net"\n'
                 "PATH=nope\nJOBAPP_TIMEZONE=UTC\n\n", encoding="utf-8")
    monkeypatch.delenv("JOBAPP_OWNER_EMAIL", raising=False)
    monkeypatch.delenv("JOBAPP_PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("JOBAPP_TIMEZONE", "Asia/Kolkata")
    path = os.environ["PATH"]
    cli.load_env_file(f)
    assert os.environ["JOBAPP_OWNER_EMAIL"] == "me@example.com"
    assert os.environ["JOBAPP_PUBLIC_BASE_URL"] == "https://pc.ts.net"
    assert os.environ["JOBAPP_TIMEZONE"] == "Asia/Kolkata"  # the real environment wins
    assert os.environ["PATH"] == path  # only JOBAPP_* settings


def test_log_dir_sends_output_to_a_dated_utf8_file(tmp_path, monkeypatch):
    import uvicorn

    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(cli, "create_app", lambda: "app")
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: (print("Résumé → ok"), print("err", file=sys.stderr)))
    assert cli.main(["serve", "--log-dir", str(tmp_path / "logs")]) == 0
    sys.stdout.close()
    (written,) = (tmp_path / "logs").iterdir()
    assert written.name.startswith("server-") and written.read_text(encoding="utf-8") == "Résumé → ok\nerr\n"


def test_keep_awake_is_a_no_op_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert cli.keep_awake() is False


def test_keep_awake_asks_windows_not_to_sleep(monkeypatch):
    import ctypes
    calls = []

    class K:
        @staticmethod
        def SetThreadExecutionState(flags):
            calls.append(flags)
            return 1

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"kernel32": K})(), raising=False)
    assert cli.keep_awake() is True and calls == [0x80000001]


def test_the_windows_local_ai_script_pulls_the_models_the_app_uses():
    from pathlib import Path

    from jobapp.bank_similar import EMBED_MODEL
    from jobapp.local_llm import DEFAULT_MODEL
    text = (Path(__file__).resolve().parents[1] / "scripts" / "windows" / "setup-local-ai.ps1").read_text()
    assert DEFAULT_MODEL in text and EMBED_MODEL.removesuffix(":latest") in text
    assert "Read-Host" in text  # installing Ollama is asked, never silent
