"""A fake CDP session and page for the Take over tests (no browser)."""
import asyncio


class FakeCdp:
    def __init__(self):
        self.sent, self.handlers, self.detached = [], {}, False

    def on(self, event, handler):
        self.handlers[event] = handler

    async def send(self, method, params=None):
        self.sent.append((method, params or {}))

    async def detach(self):
        self.detached = True

    def frame(self, data="QUJD", w=1280, h=900, sid=1):
        self.handlers["Page.screencastFrame"]({"data": data, "sessionId": sid,
                                                "metadata": {"deviceWidth": w, "deviceHeight": h}})

    def methods(self, name):
        return [p for m, p in self.sent if m == name]


class FakeContext:
    def __init__(self, cdp):
        self.cdp, self.listeners = cdp, []

    async def new_cdp_session(self, page):
        return self.cdp

    def on(self, event, fn):
        assert event == "page"
        self.listeners.append(fn)

    def remove_listener(self, event, fn):
        self.listeners.remove(fn)

    def popup(self, page):
        for fn in list(self.listeners):
            fn(page)


class FakePage:
    def __init__(self, url="https://www.naukri.com/job/1", cdp=None):
        self.url = url
        self.cdp = cdp or FakeCdp()
        self.context = FakeContext(self.cdp)
        self.viewport_size = {"width": 1366, "height": 860}
        self.viewports = []
        self.closed = False
        self.handlers = {}

    async def set_viewport_size(self, size):
        self.viewports.append(dict(size))

    async def wait_for_load_state(self, *a, **k):
        return None

    async def close(self):
        self.closed = True

    def on(self, event, fn):
        self.handlers[event] = fn


async def settle(n=5):
    for _ in range(n):
        await asyncio.sleep(0)


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out
