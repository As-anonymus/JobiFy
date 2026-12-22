"""The installed app updating itself."""
import hashlib
import os
import time

import httpx
import pytest

from jobapp import app_update
from jobapp.app_update import AppUpdater, finish
from jobapp.updater import Updater, UpdateRefused

FILE = b"the new JobiFy" * 1000
NOTES = "## [9.1.0] - 2027-01-01\n\n- Better\n\n## [1.0.0] - 2026-01-01\n\n- Old\n"


@pytest.fixture
def world(tmp_path):
    repo, app = tmp_path / "repo", tmp_path / "Applications" / "JobiFy.app"
    (repo).mkdir()
    (repo / "pyproject.toml").write_text('[project]\nversion = "1.0.0"')
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "JobiFy").write_text("old")

    class World:
        sums = f"{hashlib.sha256(FILE).hexdigest()}  JobiFy.dmg\n"
        name, body, offline, closed, started, ready = "Download JobiFy 9.1.0", FILE, False, 0, [], True

    w = World()
    w.started = []

    def handler(req):
        if w.offline:
            raise httpx.ConnectError("no")
        path = req.url.path
        if path.endswith("/tags/installer"):
            return httpx.Response(200, json={"name": w.name})
        if path.endswith("CHANGELOG.md"):
            return httpx.Response(200, text=NOTES)
        return httpx.Response(200, text=w.sums) if path.endswith("SHA256SUMS.txt") else httpx.Response(200, content=w.body)

    def closed():
        w.closed += 1

    w.app = app
    w.up = AppUpdater(tmp_path / "data", app=app, repo=repo, platform="darwin", quit_app=closed, idle=lambda: w.ready,
                      http=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
                      popen=lambda cmd, **kw: w.started.append((cmd, kw)))
    return w


@pytest.fixture(autouse=True)
def plain_copy(monkeypatch):
    import shutil

    monkeypatch.setattr(app_update, "copy_app", lambda a, b, platform="": (shutil.rmtree(b, ignore_errors=True), shutil.copytree(a, b)))


def run(w):
    w.up.fetch()
    w.up.start("http://127.0.0.1:8000/api/health")
    for _ in range(200):
        if w.closed or w.up.state()["phase"] == "failed":
            break
        time.sleep(0.02)
    return w.up.state()


def test_a_newer_version_is_offered_with_its_notes(world):
    assert world.up.status()["available"] is False
    assert world.up.fetch()
    s = world.up.status()
    assert s["mode"] == "app" and s["can_update"] and s["latest_version"] == "9.1.0"
    assert [c["version"] for c in s["changes"]] == ["9.1.0"]
    world.name = "Download JobiFy 1.0.0"
    world.up.fetch()
    assert world.up.status()["available"] is False
    with pytest.raises(UpdateRefused):
        world.up.start("http://127.0.0.1:8000/api/health")


def test_offline_or_a_strange_page_is_only_an_error_line(world):
    world.offline = True
    assert not world.up.fetch() and "GitHub" in world.up.status()["check_error"]
    world.offline, world.name = False, "Something else"
    assert not world.up.fetch()


def test_the_update_is_checked_handed_over_and_the_app_closes(world):
    state = run(world)
    assert state["phase"] == "restarting" and world.closed == 1 and world.up.busy()
    ((cmd, kw),) = world.started
    assert cmd[1] == "--finish-update" and "previous" in cmd[0] and cmd[cmd.index("--pid") + 1] == str(os.getpid())
    assert cmd[cmd.index("--target") + 1] == "9.1.0" and kw["start_new_session"]
    assert (world.up.folder / "previous" / "JobiFy.app" / "Contents" / "MacOS" / "JobiFy").read_text() == "old"


@pytest.mark.parametrize("change,words", [
    ({"body": b"tampered"}, "checksum"), ({"sums": "abc  Other.dmg\n"}, "checksum"), ({"ready": False}, "being sent")])
def test_a_bad_download_or_a_running_application_changes_nothing(world, change, words):
    for k, v in change.items():
        setattr(world, k, v)
    state = run(world)
    assert state["phase"] == "failed" and words in state["message"]
    assert world.closed == 0 and world.started == [] and not world.up.busy()


def test_an_app_opened_from_the_download_says_where_to_put_it(world):
    world.up.fetch()
    world.up.app = type(world.app)("/Volumes/JobiFy/JobiFy.app")
    assert "Applications" in world.up.status()["blocked"] and not world.up.status()["can_update"]


class Process:
    def __init__(self):
        self.stopped = False

    def poll(self):
        return 0 if self.stopped else None

    def terminate(self):
        self.stopped = True

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def after(world, monkeypatch, tmp_path):
    """The helper's side: `comes_up` is the version the installed app then answers with."""
    previous = tmp_path / "previous" / "JobiFy.app"
    app_update.copy_app(world.app, previous)
    versions, launched = [], []
    marker = world.app / "Contents" / "MacOS" / "JobiFy"

    def launch(app, port):
        launched.append(marker.read_text())
        return Process()

    monkeypatch.setattr(app_update, "_launch", launch)
    monkeypatch.setattr(app_update, "_gone", lambda *a: True)
    monkeypatch.setattr(app_update, "running_version", lambda port: {"new": versions[0], "old": "1.0.0"}[launched[-1]])
    monkeypatch.setattr(app_update, "put_back", lambda prev, app: app_update.copy_app(prev, app))

    def go(comes_up, install=lambda installer, app: marker.write_text("new")):
        versions[:] = [comes_up]
        ok = finish(1, tmp_path / "x.dmg", world.app, previous, "9.1.0", 8000, tmp_path / "data", install=install, start_timeout_s=0.1)
        return ok, launched, Updater(tmp_path / "data").state()

    return go


def test_the_new_version_runs(after):
    ok, launched, state = after("9.1.0")
    assert ok and launched == ["new"] and state["phase"] == "done"


def test_a_version_that_does_not_start_is_undone(after):
    ok, launched, state = after(None)
    assert not ok and launched == ["new", "old"] and state["phase"] == "failed" and "previous version is back" in state["message"]


def test_a_failed_install_is_undone(after):
    def broken(installer, app):
        raise OSError("disk full")

    ok, launched, state = after("9.1.0", broken)
    assert not ok and launched == ["old"] and "couldn't be installed" in state["message"]


def test_nothing_is_installed_while_the_app_still_runs(world, monkeypatch, tmp_path):
    monkeypatch.setattr(app_update, "_gone", lambda *a: False)
    touched = []
    assert not finish(1, tmp_path / "x", world.app, tmp_path, "9.1.0", 8000, tmp_path / "data", install=lambda *a: touched.append(1))
    assert not touched
