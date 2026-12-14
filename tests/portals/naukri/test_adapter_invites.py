import json

import pytest

from jobapp.portals.base import PortalError, PortalNeedsLogin
from jobapp.portals.naukri import selectors as S
from jobapp.portals.naukri.adapter import NaukriAdapter
from helpers import FIXTURES, FakeBrowser, fake_capture

INBOX = "https://www.naukri.com/mnjuser/inbox"


def inbox() -> dict:
    return json.loads((FIXTURES / "naukri" / "invites" / "inbox_list.json").read_text())["body"]


def adapter(monkeypatch, status=200, data=None, final_url=INBOX):
    a = NaukriAdapter(FakeBrowser())
    seen = []

    async def capture(page, url, marker):
        seen.append((url, marker))
        return await fake_capture(status, data, final_url)(page, url, marker)

    monkeypatch.setattr(a, "_capture_json", capture)
    return a, seen


async def test_discover_invites_parses_fixture(monkeypatch):
    a, seen = adapter(monkeypatch, data=inbox())
    posts = await a.discover_invites()
    assert seen == [(S.INBOX_URL, S.INVITES_MARKER)]
    assert S.INBOX_URL == INBOX and S.INVITES_MARKER == "ni-inboxusermails-svc-tmpl"
    assert len(posts) == 3 and all(p.invite is not None for p in posts)
    assert {p.found_via for p in posts} == {"invite"}


async def test_discover_invites_login_wall(monkeypatch):
    a, _ = adapter(monkeypatch, final_url="https://www.naukri.com/nlogin/login")
    with pytest.raises(PortalNeedsLogin):
        await a.discover_invites()


async def test_discover_invites_http_error(monkeypatch):
    a, _ = adapter(monkeypatch, status=500)
    with pytest.raises(PortalError, match="invites returned HTTP 500"):
        await a.discover_invites()


async def test_discover_invites_no_response(monkeypatch):
    a, _ = adapter(monkeypatch, data=None)
    with pytest.raises(PortalError, match="no invites response received"):
        await a.discover_invites()


async def test_fetch_details_for_invite_does_not_navigate(monkeypatch):
    from helpers import posting
    from jobapp.portals.base import InviteInfo

    class Boom:
        async def context(self, portal):
            raise AssertionError("no page may be opened for an invite")

    a = NaukriAdapter(Boom())

    async def capture(*args):
        raise AssertionError("no navigation for an invite")

    monkeypatch.setattr(a, "_capture_json", capture)
    inv = posting("I1", url=INBOX, description="Mail hr@acme.in please",
                  invite=InviteInfo("direct", "nvite", None, "Mail hr@acme.in please", None))
    d = await a.fetch_details(inv)
    assert d.complete and d.description == "Mail hr@acme.in please" and d.emails == ("hr@acme.in",)
    assert d.external_url is None


async def test_apply_maps_mid_chatbot_401_to_needs_login(monkeypatch):
    from jobapp.portals.base import ApplyResult

    class Page:
        def on(self, *a): pass
        def remove_listener(self, *a): pass
        def locator(self, *a): return None
        async def add_locator_handler(self, *a): pass

    class Ctx:
        async def new_page(self): return Page()

    class Browser:
        async def context(self, portal): return Ctx()

    a = NaukriAdapter(Browser())

    async def apply_on(page, job, bank, traffic):
        traffic.record("respond", 401, {"message": "denied"})
        return ApplyResult("failed", reason="Chatbot reported an error")

    async def noop(*args, **kw):
        return None

    monkeypatch.setattr(a, "_apply_on", apply_on)
    monkeypatch.setattr(a, "_close", noop)
    monkeypatch.setattr(a, "_screenshot", noop)
    job = type("J", (), {"portal_job_id": "123"})()
    with pytest.raises(PortalNeedsLogin):
        await a.apply(job, None)
