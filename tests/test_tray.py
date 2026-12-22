"""What the icon's menu shows and does (the drawing itself is checked by packaging/check.py)."""
import plistlib
import sys
from pathlib import Path

import pytest

from jobapp import login_item
from jobapp.main import create_app
from jobapp.models import AppSettings
from jobapp.tray import Control


@pytest.fixture
def control(settings, engine, monkeypatch):
    monkeypatch.setattr(login_item, "enabled", lambda: False)
    c = Control(create_app(settings, engine=engine), 8000, lambda: closed.append(1))
    closed = c.closed = []
    return c


def test_the_title_says_how_it_is_going(control, make_application):
    assert Control.title(control.snapshot()) == "JobiFy is running"
    make_application(status="needs_answer")
    assert Control.title(control.snapshot()) == "JobiFy is running · 1 needs your answer"
    control.toggle_pause()
    assert Control.title(control.snapshot()) == "JobiFy is paused"
    control.toggle_pause()
    assert not control.snapshot()["paused"]


def test_quit_waits_for_an_application(control, make_application, session):
    a = make_application(status="applying")
    control.quit()
    assert not control.closed and "Quit when it's done" in Control.title(control.snapshot())
    a.status = "applied"
    session.commit()
    control.quit()
    assert control.closed


def test_a_new_install_is_asked_to_finish(settings_factory, engine):
    c = Control(create_app(settings_factory(owner_email=""), engine=engine), 8000, lambda: None)
    assert Control.title(c.snapshot()) == "JobiFy: finish setting up"


def test_the_app_is_found_from_its_program():
    assert login_item.app_path("/Applications/JobiFy.app/Contents/MacOS/JobiFy", "darwin") == Path("/Applications/JobiFy.app")
    assert login_item.misplaced(Path("/Volumes/JobiFy/JobiFy.app"))
    assert login_item.misplaced(Path("/private/var/folders/x/AppTranslocation/1/d/JobiFy.app"))
    assert not login_item.misplaced(Path("/Applications/JobiFy.app"))


@pytest.mark.skipif(sys.platform != "darwin", reason="Mac only")
def test_start_at_sign_in_on_the_mac(tmp_path, monkeypatch):
    monkeypatch.setattr(login_item.Path, "home", lambda: tmp_path)
    login_item.set_enabled(True, Path("/Applications/JobiFy.app"))
    agent = plistlib.loads((tmp_path / "Library/LaunchAgents/com.jobify.app.plist").read_bytes())
    assert agent["ProgramArguments"] == ["/usr/bin/open", "-g", "/Applications/JobiFy.app", "--args", "--no-browser"]
    assert login_item.enabled()
    login_item.set_enabled(False, Path("/Applications/JobiFy.app"))
    assert not login_item.enabled()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_start_at_sign_in_on_windows():
    was = login_item.enabled()
    login_item.set_enabled(True, Path("C:/x"))
    assert login_item.enabled()
    login_item.set_enabled(was, Path("C:/x"))
