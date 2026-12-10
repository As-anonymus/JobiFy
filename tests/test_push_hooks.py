import pytest
from helpers import NOW, FakeApplyAdapter
from jobapp import push
from jobapp.answers import Question
from jobapp.portals.base import ApplyResult, PortalNeedsLogin
from test_apply_queue import at, make_queue  # noqa: F401  (fixtures)


@pytest.fixture
def events(monkeypatch):
    calls = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: calls.append(a))
    return calls


async def test_applied_notifies(make_application, make_queue, events):
    make_application(status="queued", company="Acme", title="DS")
    await make_queue(FakeApplyAdapter([ApplyResult("applied")]))._run("naukri")
    assert [e[0] for e in events] == ["applied"] and "Acme" in events[0][2] and events[0][3] == "/tracker"


async def test_needs_answer_notifies(make_application, make_queue, events):
    make_application(status="queued")
    r = ApplyResult("needs_answer", questions=(Question("Expected CTC?", "number"),))
    await make_queue(FakeApplyAdapter([r]))._run("naukri")
    assert [e[0] for e in events] == ["needs_answer"] and events[0][3] == "/review?seg=needs"
    assert "CTC" not in " ".join(map(str, events[0]))  # the question text is not pushed


async def test_login_wall_notifies_once_on_transition(make_application, make_queue, events):
    make_application(status="queued")
    q = make_queue(FakeApplyAdapter([PortalNeedsLogin()]))
    await q._run("naukri")
    assert [e[0] for e in events] == ["needs_login"]


async def test_hook_failure_does_not_break_apply(session, make_application, make_queue, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    app = make_application(status="queued")
    monkeypatch.setattr(push, "_decide", boom)  # notify swallows it
    await make_queue(FakeApplyAdapter([ApplyResult("applied")]))._run("naukri")
    session.expire_all()
    assert session.get(type(app), app.id).status == "applied"


async def test_scan_needs_login_notifies(session, profile_row, events):
    from helpers import FakeAdapter, no_sleep
    from jobapp.scanner import run_scan
    await run_scan(session, FakeAdapter(raises=PortalNeedsLogin()), NOW, no_sleep, no_sleep)
    await run_scan(session, FakeAdapter(raises=PortalNeedsLogin()), NOW, no_sleep, no_sleep)
    assert [e[0] for e in events] == ["needs_login"]
