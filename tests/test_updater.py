"""In-app updates: status from a real git clone, the safety checks, and the hand-off to the helper."""
import subprocess

import pytest

from jobapp.updater import Updater, UpdateRefused, changelog_since

CHANGELOG = """# Changelog

## [Unreleased]

## [1.2.0] - 2026-12-20

### Added
- Update from the phone.

## [1.1.0] - 2026-12-19

### Fixed
- A thing.

## [1.0.0] - 2026-12-01

- First.
"""


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                   capture_output=True)


def write_version(repo, v):
    (repo / "pyproject.toml").write_text(f'[project]\nname = "jobapp"\nversion = "{v}"\n')


@pytest.fixture
def clone(tmp_path):
    """origin (bare) <- seed pushes 1.0.0; clone tracks origin/main."""
    origin, seed, local = tmp_path / "origin.git", tmp_path / "seed", tmp_path / "local"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    write_version(seed, "1.0.0")
    (seed / "CHANGELOG.md").write_text("# Changelog\n\n## [1.0.0] - 2026-12-01\n\n- First.\n")
    git(seed, "add", ".")
    git(seed, "commit", "-qm", "1.0.0")
    git(seed, "remote", "add", "origin", str(origin))
    git(seed, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(origin), str(local)], check=True)
    return seed, local


def release(seed, v="1.2.0"):
    write_version(seed, v)
    (seed / "CHANGELOG.md").write_text(CHANGELOG)
    git(seed, "commit", "-qam", v)
    git(seed, "push", "-q", "origin", "main")


class FakePopen:
    calls = []

    def __init__(self, args, **kw):
        FakePopen.calls.append((args, kw))


def make(local, tmp_path, **kw):
    kw.setdefault("platform", "darwin")
    kw.setdefault("env", {"XPC_SERVICE_NAME": "com.jobapp.server", "HOME": str(tmp_path)})
    kw.setdefault("which", lambda name: "/usr/bin/npm")
    return Updater(tmp_path / "data", repo=local, popen=FakePopen, **kw)


def test_changelog_since_lists_only_newer_versions():
    got = changelog_since(CHANGELOG, "1.0.0")
    assert [c["version"] for c in got] == ["1.2.0", "1.1.0"]
    assert got[0]["date"] == "2026-12-20" and "Update from the phone." in got[0]["body"]
    assert changelog_since(CHANGELOG, "1.2.0") == []


def test_status_shows_an_update_after_a_fetch(clone, tmp_path):
    seed, local = clone
    up = make(local, tmp_path)
    s = up.status()
    assert s["mode"] == "git" and s["current_version"] == "1.0.0" and not s["available"]
    release(seed)
    assert up.fetch()
    s = up.status()
    assert s["available"] and s["behind"] == 1 and s["latest_version"] == "1.2.0"
    assert [c["version"] for c in s["changes"]] == ["1.2.0", "1.1.0"]
    assert s["can_update"] and s["blocked"] is None and s["last_checked"]


def test_local_edits_block_the_update(clone, tmp_path):
    seed, local = clone
    release(seed)
    (local / "pyproject.toml").write_text("edited\n")
    up = make(local, tmp_path)
    up.fetch()
    s = up.status()
    assert not s["can_update"] and s["dirty"] == ["pyproject.toml"] and "local edits" in s["blocked"]


def test_own_commits_block_the_update(clone, tmp_path):
    seed, local = clone
    release(seed)
    (local / "notes.txt").write_text("mine\n")
    git(local, "add", "notes.txt")
    git(local, "commit", "-qm", "mine")
    up = make(local, tmp_path)
    up.fetch()
    assert "its own commits" in up.status()["blocked"]


def test_no_background_service_or_node_blocks_the_update(clone, tmp_path):
    seed, local = clone
    release(seed)
    up = make(local, tmp_path, env={"HOME": str(tmp_path)})
    up.fetch()
    assert "background service" in up.status()["blocked"]
    up = make(local, tmp_path, which=lambda name: None)
    assert "Node.js" in up.status()["blocked"]


def test_a_copy_without_upstream_is_updated_directly(tmp_path):
    repo = tmp_path / "solo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write_version(repo, "1.0.0")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "x")
    s = make(repo, tmp_path).status()
    assert s["mode"] == "direct" and not s["can_update"] and "updated directly" in s["blocked"]


def test_a_branch_made_locally_is_linked_to_github_on_check(clone, tmp_path):
    seed, local = clone
    git(local, "checkout", "-q", "-b", "claude/setup")  # e.g. a branch Claude started: it follows nothing
    up = make(local, tmp_path)
    s = up.status()
    assert s["mode"] == "unlinked" and "Tap Check now" in s["blocked"] and "origin/main" in s["blocked"]
    release(seed)
    assert up.fetch()
    s = up.status()
    assert s["mode"] == "git" and s["available"] and s["latest_version"] == "1.2.0" and s["can_update"]


def test_a_windows_copy_links_to_the_windows_branch(clone, tmp_path):
    seed, local = clone
    git(seed, "push", "-q", "origin", "main:windows-support")
    git(local, "fetch", "-q")
    git(local, "checkout", "-q", "-b", "mine")
    up = make(local, tmp_path, platform="win32", run=lambda a: subprocess.run(
        a, cwd=local, capture_output=True, text=True) if a[0] != "schtasks" else subprocess.CompletedProcess(a, 0, "", ""))
    assert up.fetch()
    assert subprocess.run(["git", "rev-parse", "--abbrev-ref", "@{u}"], cwd=local, capture_output=True,
                          text=True).stdout.strip() == "origin/windows-support"


def test_a_detached_copy_says_which_branch_to_check_out(clone, tmp_path):
    _, local = clone
    git(local, "checkout", "-q", "--detach")
    s = make(local, tmp_path, platform="win32", run=lambda a: subprocess.run(a, cwd=local, capture_output=True, text=True)
             if a[0] != "schtasks" else subprocess.CompletedProcess(a, 1, "", "")).status()
    assert s["mode"] == "unlinked" and "git checkout windows-support" in s["blocked"]


def test_without_git_the_app_says_to_install_it(clone, tmp_path):
    _, local = clone

    def run(args):
        raise FileNotFoundError(args[0])

    up = make(local, tmp_path, platform="win32", env={"LOCALAPPDATA": str(tmp_path)}, run=run)
    s = up.status()
    assert s["mode"] == "nogit" and "winget install Git.Git" in s["blocked"]
    assert not up.fetch() and "Install Git" in up.check_error


def test_a_zip_copy_cannot_update(tmp_path):
    repo = tmp_path / "zip"
    repo.mkdir()
    write_version(repo, "1.0.0")
    s = make(repo, tmp_path).status()
    assert s["mode"] == "zip" and "ZIP" in s["blocked"]


def test_start_launches_the_detached_helper_and_marks_busy(clone, tmp_path):
    seed, local = clone
    release(seed)
    FakePopen.calls.clear()
    up = make(local, tmp_path)
    up.fetch()
    st = up.start("http://127.0.0.1:8000/api/health")
    assert st["phase"] == "starting" and st["to_version"] == "1.2.0"
    (args, kw), = FakePopen.calls
    assert args[-2:] == [str(local / "scripts" / "update.sh"), "--from-app"]
    assert kw["start_new_session"] and kw["env"]["JOBAPP_HEALTH_URL"] == "http://127.0.0.1:8000/api/health"
    assert up.busy()
    assert "already running" in up.status()["blocked"]
    with pytest.raises(UpdateRefused):
        up.start("http://127.0.0.1:8000/api/health")


def test_a_silent_helper_stops_holding_the_queue(clone, tmp_path):
    seed, local = clone
    release(seed)
    up = make(local, tmp_path)
    up.fetch()
    up.start("http://x/api/health")
    up.clock = lambda: 10 ** 12  # far in the future: the state file is stale
    assert not up.busy()


def test_start_refuses_when_up_to_date(clone, tmp_path):
    _, local = clone
    with pytest.raises(UpdateRefused):
        make(local, tmp_path).start("http://x/api/health")


def test_update_api_refuses_while_an_application_is_being_sent(owner_client, make_application):
    make_application(status="applying")
    r = owner_client.post("/api/update/start")
    assert r.status_code == 409 and "being sent" in r.json()["detail"]


def test_update_status_api_is_owner_only(client, owner_client):
    assert client.get("/api/update").status_code == 401
    r = owner_client.get("/api/update")
    assert r.status_code == 200 and "current_version" in r.json()


def test_windows_runs_the_helper_as_its_own_task(clone, tmp_path):
    seed, local = clone
    release(seed)
    real = Updater(tmp_path / "x", repo=local)._run
    calls = []

    def run(args):
        if args[0] == "schtasks":
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")
        return real(args)

    up = make(local, tmp_path, platform="win32", env={"HOME": str(tmp_path)}, run=run)
    up.fetch()
    assert up.status()["supervised"]  # schtasks /query found the JobiFy task
    up.start("http://127.0.0.1:8000/api/health")
    create, go = calls[-2:]
    assert create[:4] == ["schtasks", "/create", "/tn", "JobiFy-Update"] and "-FromApp" in create[create.index("/tr") + 1]
    assert go == ["schtasks", "/run", "/tn", "JobiFy-Update"]
