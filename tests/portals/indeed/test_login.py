import pytest

from jobapp.portals.indeed import login
from helpers import no_sleep


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(login.asyncio, "sleep", no_sleep)


class Ctx:
    def __init__(self, seq):
        self.seq = list(seq)

    async def cookies(self):
        v = self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]
        return [{"name": "CTK", "value": "anon"}] + ([{"name": login.LOGIN_COOKIE, "value": v}] if v else [])


async def test_the_anonymous_tracking_cookie_alone_is_not_a_login():
    assert await login.wait_for_login(Ctx([None]), poll=1, timeout=3) is False


async def test_a_new_or_changed_session_cookie_is_a_login():
    assert await login.wait_for_login(Ctx([None, None, "new"]), poll=1, timeout=5) is True
    assert await login.wait_for_login(Ctx(["old", "old", "new"]), poll=1, timeout=5) is True
    assert await login.wait_for_login(Ctx(["old"]), poll=1, timeout=3) is False
