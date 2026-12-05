from jobapp.portals.workday.probe import wanted


def test_probe_wanted_filters_urls():
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/jobs")
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/job/Pune/Data-Scientist_R1")
    assert not wanted("https://db.wd3.myworkdayjobs.com/en-US/DBWebSite")
    assert not wanted("https://db.wd3.myworkdayjobs.com/assets/app.js")


import asyncio


from jobapp.portals.workday import probe as probe_mod


class _Browser:
    def __init__(self, *a, **k):
        pass

    async def context(self, name):
        raise RuntimeError("chrome missing\nmore")

    async def close(self):
        pass


def test_main_reports_launch_error(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(probe_mod, "BrowserManager", _Browser)
    rc = asyncio.run(probe_mod.main(["https://db.wd3.myworkdayjobs.com/en-US/DB", "--out", str(tmp_path)]))
    cap = capsys.readouterr()
    assert rc == 2
    assert probe_mod.PROFILE_BUSY in cap.out
    assert "RuntimeError: chrome missing" in cap.err


def test_main_enforces_deadline(monkeypatch, tmp_path):
    class Page:
        def is_closed(self):
            return False

        async def goto(self, url):
            await asyncio.sleep(30)

    class Ctx:
        pages = [Page()]

        def on(self, *a):
            pass

    class B(_Browser):
        async def context(self, name):
            return Ctx()

    monkeypatch.setattr(probe_mod, "BrowserManager", B)
    monkeypatch.setattr(probe_mod, "MAX_SECONDS", 0.2)
    rc = asyncio.run(probe_mod.main(["https://db.wd3.myworkdayjobs.com/en-US/DB", "--out", str(tmp_path)]))
    assert rc == 0
