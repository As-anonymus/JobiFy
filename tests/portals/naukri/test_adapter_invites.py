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
