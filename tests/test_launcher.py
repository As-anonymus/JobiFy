"""The packaged app's launcher (packaging/launcher.py)."""
import importlib.util
import os
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("launcher", Path(__file__).parents[1] / "packaging" / "launcher.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "environ", {"JOBAPP_DATA_DIR": str(tmp_path / "data")})


def test_the_data_lives_outside_the_app(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    assert launcher.default_data_dir() == tmp_path / "Library" / "Application Support" / "JobiFy"
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    os.environ["LOCALAPPDATA"] = str(tmp_path / "Local")
    assert launcher.default_data_dir() == tmp_path / "Local" / "JobiFy"


def test_settings_file_only_sets_jobapp_values_and_never_overrides(tmp_path):
    f = tmp_path / "server.env"
    f.write_text('# note\nJOBAPP_OWNER_EMAIL="a@example.com"\nPATH=/bad\nJOBAPP_DATA_DIR=/other\n', encoding="utf-8")
    before = os.environ["JOBAPP_DATA_DIR"]
    launcher.load_env_file(f)
    launcher.load_env_file(tmp_path / "missing.env")
    assert os.environ["JOBAPP_OWNER_EMAIL"] == "a@example.com"
    assert "PATH" not in os.environ and os.environ["JOBAPP_DATA_DIR"] == before


def test_opened_a_second_time_it_shows_the_running_one(monkeypatch):
    shown = []
    monkeypatch.setattr(launcher, "running", lambda port: True)
    monkeypatch.setattr(launcher.webbrowser, "open", shown.append)
    assert launcher.main(["--port", "8123", "-psn_0_1"]) == 0
    assert shown == ["http://127.0.0.1:8123/"]
    assert launcher.main(["--no-browser"]) == 0 and len(shown) == 1


def test_another_program_on_the_port_is_not_jobify():
    assert launcher.running(9) is False
