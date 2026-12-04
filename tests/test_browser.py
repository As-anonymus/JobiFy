import asyncio

import jobapp.browser as browser_mod
from jobapp.browser import BrowserManager


class FakeCtx:
    def __init__(self, fail=False):
        self.fail, self.closed = fail, False

    async def close(self):
        self.closed = True
        if self.fail:
            raise RuntimeError("boom")


class FakePw:
    def __init__(self, ctxs):
        self.launches, self.stopped, self._ctxs = 0, False, list(ctxs)
        self.chromium = self

    async def launch_persistent_context(self, *a, **k):
        await asyncio.sleep(0)
        self.launches += 1
        return self._ctxs.pop(0) if self._ctxs else FakeCtx()

    async def stop(self):
        self.stopped = True


def _patch(monkeypatch, pw, starts):
    class Starter:
        async def start(self):
            starts.append(1)
            await asyncio.sleep(0)
            return pw

    monkeypatch.setattr(browser_mod, "async_playwright", lambda: Starter())


async def test_concurrent_context_launches_once(monkeypatch, tmp_path):
    pw, starts = FakePw([]), []
    _patch(monkeypatch, pw, starts)
    m = BrowserManager(tmp_path)
    a, b = await asyncio.gather(m.context("naukri"), m.context("naukri"))
    assert a is b and pw.launches == 1 and len(starts) == 1


async def test_close_continues_past_errors(monkeypatch, tmp_path):
    first, second = FakeCtx(fail=True), FakeCtx()
    pw = FakePw([first, second])
    _patch(monkeypatch, pw, [])
    m = BrowserManager(tmp_path)
    await m.context("a")
    await m.context("b")
    await m.close()
    assert first.closed and second.closed and pw.stopped
    assert m._contexts == {} and m._pw is None
