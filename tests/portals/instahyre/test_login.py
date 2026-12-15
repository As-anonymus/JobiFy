import pytest

from jobapp.portals.instahyre import login
from helpers import no_sleep


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(login.asyncio, "sleep", no_sleep)


class Page:
    def __init__(self, urls):
        self.urls = list(urls)

    @property
    def url(self):
        return self.urls.pop(0) if len(self.urls) > 1 else self.urls[0]


async def test_signed_in_once_the_candidate_pages_open():
    page = Page(["https://www.instahyre.com/login/", "https://www.instahyre.com/login/",
                 "https://www.instahyre.com/candidate/opportunities/?matching=true"])
    assert await login.wait_for_login(page, poll=1, timeout=5) is True


async def test_the_login_page_alone_is_not_a_sign_in():
    assert await login.wait_for_login(Page(["https://www.instahyre.com/login/"]), poll=1, timeout=3) is False
    assert await login.wait_for_login(Page(["https://www.instahyre.com/candidate/x"]), poll=1, timeout=3) is True
