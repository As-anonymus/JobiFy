"""Take over on company sites: hosts, eligibility, resume attaching, and the SiteTakeover runner (fakes),
plus one real headless Chrome test for the file chooser."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session
from takeover_fakes import FakeCdp, FakePage, drain, settle

from jobapp import site_takeover as st_mod
from jobapp.models import Application
from jobapp.site_takeover import SiteTakeover
from jobapp.takeover import (SITE_ATS_DOMAINS, TakeoverRegistry, TakeoverSession, host_allowed, site_hosts,
                             site_takeover_eligible)

JOB_URL = "https://jobs.example.com/apply/1"


def _sess(**kw):
    kw.setdefault("fps", 100)
    kw.setdefault("site", True)
    kw.setdefault("allowed_hosts", site_hosts(JOB_URL))
    return TakeoverSession(1, "sites", **kw)


class SitePage(FakePage):
    def __init__(self, url="about:blank", goto_error=None):
        super().__init__(url)
        self.goto_error, self.gotos, self.popup_handlers = goto_error, [], {}

    async def goto(self, url, **kw):
        self.gotos.append((url, kw))
        if self.goto_error:
            raise self.goto_error
        self.url = url

    def remove_listener(self, event, fn):
        self.handlers.pop(event, None)


class FakeChooser:
    def __init__(self, page):
        self.page, self.files = page, None

    async def set_files(self, path):
        self.files = path


class FakeBrowser:
    def __init__(self, page):
        self.page = page

    async def context(self, portal):
        assert portal == "sites"
        return SimpleNamespace(new_page=self._new)

    async def _new(self):
        return self.page


async def _live(sess, page):
    task = asyncio.create_task(sess.hand_over(page))
    for _ in range(50):
        await asyncio.sleep(0.005)
        if page.cdp.methods("Page.startScreencast"):
            break
    return task


# -- pure ---------------------------------------------------------------------------------------------


def test_site_hosts_parent_domain_and_public_suffix():
    assert site_hosts("https://jobs.vodafone.com/x") == {"jobs.vodafone.com", "vodafone.com"}
    tcs = site_hosts("https://careers.tcs.co.in/x")
    assert "tcs.co.in" in tcs and "co.in" not in tcs
    assert site_hosts("https://acme.com/x") == {"acme.com"}
    assert site_hosts("not a url") == set()
    assert site_hosts("https://acme.co.jp/x") == {"acme.co.jp"}
    assert site_hosts("https://a.com.sg/x") == {"a.com.sg"}
    assert site_hosts("https://x.org.uk/x") == {"x.org.uk"}
    assert site_hosts("https://x.github.io/x") == {"x.github.io"}
    assert site_hosts("https://recruit.nic.in/x") == {"recruit.nic.in"}
    assert site_hosts("https://jobs.acme.co.jp/x") == {"jobs.acme.co.jp", "acme.co.jp"}
    assert site_hosts("https://a.b.github.io/x") == {"a.b.github.io"}
    assert site_hosts("http://10.1.2.3/") == {"10.1.2.3"}


def test_ats_domains_allowed_on_site_session():
    for d in SITE_ATS_DOMAINS:
        assert host_allowed("sites", f"https://boards.{d}/acme/1")
    assert host_allowed("sites", "https://vodafone.com/x", {"vodafone.com"})
    assert not host_allowed("sites", "https://evil.example.org/x", {"vodafone.com"})
    assert not host_allowed("sites", "https://notvodafone.com/x", {"vodafone.com"})
    assert not host_allowed("naukri", "https://boards.greenhouse.io/x")  # only site sessions get the ATS list
    assert host_allowed("naukri", "https://boards.greenhouse.io/x", {"greenhouse.io"})


def _app(make_application, **job):
    a = make_application(status=job.pop("status", "matched"))
    a.job.external_kind = job.pop("external_kind", "other")
    a.job.external_url = job.pop("external_url", JOB_URL)
    for k, v in job.items():
        setattr(a.job, k, v)
    return a


def test_eligibility(make_application, session):
    assert site_takeover_eligible(_app(make_application))
    assert not site_takeover_eligible(_app(make_application, external_url="https://www.linkedin.com/jobs/view/1"))
    assert not site_takeover_eligible(_app(make_application, invite_kind="form"))
    assert not site_takeover_eligible(_app(make_application, invite_kind="mail"))
    assert not site_takeover_eligible(_app(make_application, status="applied"))
    assert not site_takeover_eligible(_app(make_application, external_kind="workday"))
    assert not site_takeover_eligible(_app(make_application, external_url="javascript:alert(1)"))
    assert not site_takeover_eligible(_app(make_application, external_url=None))


# -- session ----------------------------------------------------------------------------------------------


async def test_state_messages_carry_site_and_can_allow():
    sess = _sess()
    q = sess.subscribe()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    page.url = "https://sso.other.org/login"
    await asyncio.sleep(0.05)
    msgs = drain(q)
    assert {"type": "state", "state": "live", "site": True} in msgs
    assert {"type": "state", "state": "offhost", "host": "sso.other.org", "site": True, "can_allow": True} in msgs
    sess.done()
    await task
    plain = TakeoverSession(2, "naukri")
    assert plain.subscribe().get_nowait() == {"type": "state", "state": "waiting"}


async def test_site_offhost_blocks_input_until_allow():
    sess = _sess()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    page.url = "https://sso.other.org/login"  # a redirect the page made by itself
    await sess.handle_input({"type": "tap", "x": 10, "y": 10})
    assert not page.cdp.methods("Input.dispatchMouseEvent")
    await sess.handle_input({"type": "allow"})  # no host: ignored
    await sess.handle_input({"type": "allow", "host": "other.example"})  # not the host shown: ignored
    assert sess.state == "offhost" and "sso.other.org" not in sess.allowed_hosts
    await sess.handle_input({"type": "allow", "host": "SSO.other.org"})
    assert sess.state == "live" and "sso.other.org" in sess.allowed_hosts
    await sess.handle_input({"type": "tap", "x": 10, "y": 10})
    assert page.cdp.methods("Input.dispatchMouseEvent")
    sess.done()
    await task


async def test_allow_ignored_for_portal_sessions():
    sess = TakeoverSession(1, "naukri", fps=100)
    page = SitePage("https://www.naukri.com/x")
    task = await _live(sess, page)
    page.url = "https://sso.other.org/login"
    await sess.handle_input({"type": "allow"})
    assert sess.state == "offhost" and not sess.allowed_hosts
    sess.done()
    await task


async def test_allow_after_a_redirect_is_ignored():
    sess = _sess()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    page.url = "https://accounts.google.com/x"
    await sess.handle_input({"type": "tap", "x": 1, "y": 1})
    page.url = "https://attacker.example/"  # the page moved on before the tap on Allow landed
    await sess.handle_input({"type": "allow", "host": "accounts.google.com"})
    assert "attacker.example" not in sess.allowed_hosts and sess.state == "offhost"
    page.url = "chrome://settings"
    await sess.handle_input({"type": "allow", "host": "settings"})
    assert "settings" not in sess.allowed_hosts
    sess.done()
    await task


async def test_allow_ignored_when_not_offhost():
    sess = _sess()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    await sess.handle_input({"type": "allow", "host": "jobs.example.com"})
    assert sess.allowed_hosts == site_hosts(JOB_URL)
    sess.done()
    await task


async def test_filechooser_on_main_page_and_followed_popup_gets_resume(tmp_path):
    resume = tmp_path / "r.pdf"
    resume.write_bytes(b"%PDF-1.4 test")
    sess = _sess(resume_path=resume)
    q = sess.subscribe()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    main = FakeChooser(page)
    page.handlers["filechooser"](main)
    popup = SitePage("https://boards.greenhouse.io/up")
    page.context.popup(popup)
    await asyncio.sleep(0.05)
    assert "filechooser" in popup.handlers  # a popup's chooser is heard too
    pop = FakeChooser(popup)
    popup.handlers["filechooser"](pop)
    await asyncio.sleep(0.05)
    assert main.files == resume and pop.files == resume
    assert {"type": "notice", "text": "Resume attached"} in drain(q)
    sess.done()
    await task


async def test_filechooser_missing_resume_and_offhost_page(tmp_path):
    sess = _sess(resume_path=tmp_path / "nope.pdf")
    q = sess.subscribe()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    c = FakeChooser(page)
    page.handlers["filechooser"](c)
    await asyncio.sleep(0.05)
    assert c.files is None and {"type": "notice", "text": "Resume file not found"} in drain(q)
    sess.resume_path = tmp_path
    (tmp_path / "ok.pdf").write_bytes(b"x")
    sess.resume_path = tmp_path / "ok.pdf"
    page.url = "https://evil.example.org/"
    c2 = FakeChooser(page)
    c2.page = page
    page.handlers["filechooser"](c2)
    await asyncio.sleep(0.05)
    assert c2.files is None  # never to a site that is not allowed
    sess.done()
    await task


async def test_site_popup_off_host_is_followed_not_closed():
    sess = _sess()
    page = SitePage(JOB_URL)
    task = await _live(sess, page)
    popup = SitePage("https://sso.other.org/")
    page.context.popup(popup)
    await asyncio.sleep(0.1)
    assert not popup.closed and sess.state == "offhost" and sess.host == "sso.other.org"
    sess.done()
    await task


# -- runner -------------------------------------------------------------------------------------------------


@pytest.fixture
def runner(engine):
    def make(page):
        reg = TakeoverRegistry()
        return SiteTakeover(lambda: Session(engine), FakeBrowser(page), reg), reg
    return make


def _start(make_application, session, reg, **kw):
    app = _app(make_application)
    app.status = "takeover"
    session.commit()
    sess = TakeoverSession(app.id, "sites", site=True, allowed_hosts=site_hosts(JOB_URL), fps=100, **kw)
    reg.add(sess)
    return app, sess


def _row(session, app_id):
    session.expire_all()
    return session.get(Application, app_id)


async def _handed(sess):
    for _ in range(200):
        if sess.is_live:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never handed over")


async def test_done_marks_applied_and_queues_mail(session, make_application, runner, monkeypatch):
    mails = []
    monkeypatch.setattr(st_mod.mailer, "queue_mail", lambda s, a, src: mails.append((a.id, src)))
    page = SitePage()
    st, reg = runner(page)
    app, sess = _start(make_application, session, reg)
    end = sess.subscribe()
    task = asyncio.create_task(st.run(app.id, sess))
    await _handed(sess)
    assert page.gotos[0][0] == JOB_URL and page.gotos[0][1]["timeout"] == 30_000
    sess.done()
    await asyncio.wait_for(task, 5)
    row = _row(session, app.id)
    assert row.status == "applied"
    ev = [(e.kind, e.source, e.detail) for e in row.events]
    assert ("applied", "owner", "Applied on the company site (you confirmed)") in ev
    assert mails == [(app.id, "auto")]
    assert page.closed and reg.live() is None
    assert drain(end)[-1] == {"type": "state", "state": "ended", "reason": "done", "status": "applied", "site": True}


async def test_cancel_returns_to_matched(session, make_application, runner):
    page = SitePage()
    st, reg = runner(page)
    app, sess = _start(make_application, session, reg)
    task = asyncio.create_task(st.run(app.id, sess))
    await _handed(sess)
    sess.cancel()
    await asyncio.wait_for(task, 5)
    row = _row(session, app.id)
    assert row.status == "matched" and not row.priority
    assert ("takeover_ended", "cancel") in [(e.kind, e.detail) for e in row.events]
    assert page.closed and reg.live() is None


async def test_cancel_during_goto_returns_to_matched(session, make_application, runner):
    class Slow(SitePage):
        async def goto(self, url, **kw):
            await asyncio.sleep(30)

    page = Slow()
    st, reg = runner(page)
    app, sess = _start(make_application, session, reg)
    task = asyncio.create_task(st.run(app.id, sess))
    await asyncio.sleep(0.05)
    sess.cancel()
    await asyncio.wait_for(task, 5)
    assert _row(session, app.id).status == "matched" and page.closed and reg.live() is None


async def test_goto_failure_still_hands_over(session, make_application, runner):
    page = SitePage(goto_error=RuntimeError("net::ERR_NAME_NOT_RESOLVED"))
    st, reg = runner(page)
    app, sess = _start(make_application, session, reg)
    task = asyncio.create_task(st.run(app.id, sess))
    await _handed(sess)
    sess.cancel()
    await asyncio.wait_for(task, 5)
    assert _row(session, app.id).status == "matched"


async def test_browser_failure_returns_to_matched(session, make_application, engine):
    class Broken:
        async def context(self, portal):
            raise RuntimeError("no chrome")

    reg = TakeoverRegistry()
    st = SiteTakeover(lambda: Session(engine), Broken(), reg)
    app, sess = _start(make_application, session, reg)
    await asyncio.wait_for(st.run(app.id, sess), 5)
    assert _row(session, app.id).status == "matched" and reg.live() is None


async def test_record_failure_still_leaves_takeover(session, make_application, runner, monkeypatch):
    page = SitePage()
    st, reg = runner(page)
    app, sess = _start(make_application, session, reg)
    monkeypatch.setattr(SiteTakeover, "_record", staticmethod(lambda *a: (_ for _ in ()).throw(RuntimeError("db"))))
    task = asyncio.create_task(st.run(app.id, sess))
    await _handed(sess)
    sess.done()
    await asyncio.wait_for(task, 5)
    assert _row(session, app.id).status == "matched" and reg.live() is None


async def test_site_abandon_returns_to_matched(session, make_application, runner, engine):
    from jobapp.api.takeover import _cancel_waiting

    page = SitePage()
    st, reg = runner(page)
    app, sess = _start(make_application, session, reg, grace=0.05,
                       on_abandon=lambda: _cancel_waiting(engine, reg, app_id[0], "cancel"))
    app_id = [app.id]
    sess.arm_abandon()  # the phone never opens the stream
    task = asyncio.create_task(st.run(app.id, sess))
    await asyncio.wait_for(task, 5)
    row = _row(session, app.id)
    assert row.status == "matched" and reg.live() is None


# -- restart ------------------------------------------------------------------------------------------------


def test_restart_restores_site_takeover_to_matched(session, make_application, tmp_path):
    from jobapp.apply_queue import ApplyQueue
    from jobapp.locks import PortalLocks

    site = _app(make_application)
    site.status = "takeover"
    naukri = make_application(status="needs_answer")
    naukri.status = "takeover_queued"
    session.commit()
    q = ApplyQueue(lambda: Session(session.get_bind()), {}, PortalLocks(), browser=None,
                   screenshots_dir=tmp_path / "s", takeovers=TakeoverRegistry())
    q._requeue_stale()
    assert _row(session, site.id).status == "matched"
    assert _row(session, naukri.id).status == "needs_answer"


# -- a real headless Chrome -----------------------------------------------------------------------------------


@pytest.mark.browser
async def test_filechooser_sets_resume_bytes(tmp_path):
    from playwright.async_api import async_playwright

    resume = tmp_path / "Resume_Test.pdf"
    resume.write_bytes(b"%PDF-1.4\n" + bytes(range(256)) * 4)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome", headless=True, proxy={"server": "http://127.0.0.1:9"},
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"])
        ctx = await browser.new_context(viewport={"width": 1366, "height": 860})
        await ctx.route("**/*", lambda route: route.abort())
        page = await ctx.new_page()
        await page.set_content('<body style="margin:0"><input id="f" type="file" '
                               'style="position:absolute;left:100px;top:100px;width:300px;height:60px"></body>')
        sess = TakeoverSession(1, "sites", site=True, allowed_hosts={"jobs.example.com"}, resume_path=resume, fps=10)
        q = sess.subscribe()
        task = asyncio.create_task(sess.hand_over(page))
        try:
            for _ in range(100):
                await asyncio.sleep(0.05)
                if sess.is_live and sess._cdp is not None:
                    break
            await sess.handle_input({"type": "tap", "x": 150, "y": 130})
            for _ in range(100):
                if await page.evaluate("document.getElementById('f').files.length"):
                    break
                await asyncio.sleep(0.05)
            info = await page.evaluate("({n: document.getElementById('f').files[0].name,"
                                       " s: document.getElementById('f').files[0].size})")
            assert info == {"n": "Resume_Test.pdf", "s": resume.stat().st_size}
            assert {"type": "notice", "text": "Resume attached"} in drain(q)
        finally:
            sess.done()
            await task
            await ctx.close()
            await browser.close()
