"""LinkedInAdapter wiring over a fake browser: no Chrome, no network."""
from types import SimpleNamespace

import pytest

from jobapp.answers import AnswerBank
from jobapp.portals.base import PortalNeedsLogin, supports_apply
from jobapp.portals.linkedin.adapter import LinkedInAdapter


class FakePage:
    def __init__(self, final_url):
        self.url = "about:blank"
        self._final = final_url
        self.closed = False
        self.opened = None

    async def goto(self, url, **kw):
        self.opened, self.url = url, self._final

    async def close(self):
        self.closed = True

    async def screenshot(self, **kw):
        return None


class FakeBrowser:
    def __init__(self, page):
        self.page = page
        self.portals = []

    async def context(self, portal):
        self.portals.append(portal)
        page = self.page
        return SimpleNamespace(new_page=lambda: _async(page))


async def _async(value):
    return value


JOB = SimpleNamespace(url="https://www.linkedin.com/jobs/view/1", external_url="https://www.linkedin.com/jobs/view/1",
                      company="Example Corp")


def adapter(page, settings):
    return LinkedInAdapter(FakeBrowser(page), settings)


async def test_checkpoint_after_open_raises_needs_login_and_closes_the_page(settings):
    page = FakePage("https://www.linkedin.com/checkpoint/challenge/abc")
    a = adapter(page, settings)
    with pytest.raises(PortalNeedsLogin):
        await a.apply(JOB, AnswerBank([]))
    assert page.opened == JOB.url and page.closed and a._browser.portals == ["linkedin"]


async def test_discovery_belongs_to_apify(settings):
    a = adapter(FakePage("x"), settings)
    assert a.name == "linkedin" and supports_apply(a)
    with pytest.raises(NotImplementedError):
        await a.discover(None)
    with pytest.raises(NotImplementedError):
        await a.fetch_details(None)
