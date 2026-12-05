from jobapp.portals.workday.apply_recorder import wanted


def test_recorder_wanted_filters_urls():
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/cxs/db/DBWebSite/job/x/apply")
    assert wanted("https://db.wd3.myworkdayjobs.com/wday/authgwy/db/login?x=1")
    assert not wanted("https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/x")
    assert not wanted("https://db.wd3.myworkdayjobs.com/assets/app.js?next=/wday/")


def test_password_goes_to_clipboard_via_stdin_not_argv(monkeypatch):
    from jobapp.portals.workday import apply_recorder

    calls = []
    monkeypatch.setattr(apply_recorder.subprocess, "run", lambda args, **kw: calls.append((args, kw)))
    apply_recorder.copy_to_clipboard("s3cret-Value")
    assert calls == [(["pbcopy"], {"input": b"s3cret-Value", "check": True})]


def test_main_never_prints_the_password(monkeypatch, capsys, tmp_path):
    import asyncio

    from jobapp.portals.workday import apply_recorder

    copied = []

    class FakeCtx:
        pages = []

        def on(self, *a):
            pass

        async def new_page(self):
            class P:
                async def goto(self, url):
                    pass
            return P()

    class FakeBrowser:
        def __init__(self, *a, **kw):
            pass

        async def context(self, name):
            return FakeCtx()

        async def close(self):
            pass

    async def fake_record(*a, **kw):
        pass

    async def fake_drain(self):
        pass

    monkeypatch.setattr(apply_recorder, "BrowserManager", FakeBrowser)
    monkeypatch.setattr(apply_recorder, "get_or_create_password", lambda tenant: ("s3cret-Value", True))
    monkeypatch.setattr(apply_recorder, "copy_to_clipboard", copied.append)
    monkeypatch.setattr(apply_recorder, "record", fake_record)
    monkeypatch.setattr(apply_recorder.WorkdayRecorder, "drain", fake_drain)
    monkeypatch.setattr(apply_recorder, "use_system_trust", lambda: None)
    rc = asyncio.run(apply_recorder.main(
        ["https://expedia.wd108.myworkdayjobs.com/en-US/search/job/x_R-1", "--out", str(tmp_path)]))
    out = capsys.readouterr()
    assert rc == 0 and copied == ["s3cret-Value"]
    assert "s3cret-Value" not in out.out + out.err
    assert "clipboard" in out.out
