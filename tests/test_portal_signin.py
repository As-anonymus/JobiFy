"""Sign in from the phone: the runner (fakes) and the endpoint."""
import asyncio

from sqlalchemy.orm import Session

from takeover_fakes import FakePage
from jobapp.models import PortalState
from jobapp.portal_signin import SIGN_IN, PortalSignIn, portal_for
from jobapp.takeover import TakeoverRegistry, TakeoverSession


class LoginPage(FakePage):
    async def goto(self, url, **kw):
        self.url = url


class Ctx:
    def __init__(self, page, cookies=()):
        self.page, self.jar = page, list(cookies)

    async def cookies(self):
        return list(self.jar)

    async def new_page(self):
        return self.page


class Browser:
    def __init__(self, ctx):
        self.ctx, self.asked = ctx, []

    async def context(self, portal):
        self.asked.append(portal)
        return self.ctx


async def _handed(sess):
    for _ in range(400):
        if sess.is_live:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never handed over")


def _runner(engine, ctx, kicks):
    reg = TakeoverRegistry()
    return PortalSignIn(lambda: Session(engine), Browser(ctx), reg, kick=kicks.append, poll=0.01, settle=0), reg


def _health(engine, portal):
    with Session(engine) as s:
        st = s.get(PortalState, portal)
        return st.health if st else None


async def test_a_new_linkedin_session_cookie_ends_the_sign_in_and_marks_it_signed_in(engine):
    page = LoginPage("about:blank")
    ctx, kicks = Ctx(page, [{"name": "li_at", "value": "old"}]), []
    runner, reg = _runner(engine, ctx, kicks)
    sess = TakeoverSession(SIGN_IN["linkedin"][0], "linkedin", fps=100)
    reg.add(sess)
    q = sess.subscribe()
    task = asyncio.create_task(runner.run("linkedin", sess))
    await _handed(sess)
    assert page.url == "https://www.linkedin.com/login"
    ctx.jar = [{"name": "li_at", "value": "fresh"}]  # the owner signed in
    await asyncio.wait_for(task, 5)
    msgs = []
    while not q.empty():
        msgs.append(q.get_nowait())
    assert msgs[-1] == {"type": "state", "state": "ended", "reason": "done", "status": "signed_in"}
    assert _health(engine, "linkedin") == "ok" and kicks == ["linkedin"]
    assert page.closed and reg.live() is None


async def test_cancel_without_signing_in_changes_nothing(engine):
    with Session(engine) as s:
        st = s.get(PortalState, "naukri") or PortalState(portal="naukri")
        st.health = "login_required"
        s.add(st)
        s.commit()
    page = LoginPage()
    ctx, kicks = Ctx(page, [{"name": "nauk_at", "value": "old"}]), []
    runner, reg = _runner(engine, ctx, kicks)
    sess = TakeoverSession(SIGN_IN["naukri"][0], "naukri", fps=100)
    reg.add(sess)
    task = asyncio.create_task(runner.run("naukri", sess))
    await _handed(sess)
    sess.cancel()
    await asyncio.wait_for(task, 5)
    assert _health(engine, "naukri") == "login_required" and kicks == [] and reg.live() is None


async def test_im_signed_in_counts_only_off_the_login_page(engine):
    page = LoginPage()
    ctx, kicks = Ctx(page, [{"name": "li_at", "value": "same"}]), []
    runner, reg = _runner(engine, ctx, kicks)
    sess = TakeoverSession(SIGN_IN["linkedin"][0], "linkedin", fps=100)
    reg.add(sess)
    task = asyncio.create_task(runner.run("linkedin", sess))
    await _handed(sess)
    page.url = "https://www.linkedin.com/feed/"  # already signed in: LinkedIn showed the feed
    sess.done()
    await asyncio.wait_for(task, 5)
    assert _health(engine, "linkedin") == "ok"


def test_sign_in_ids_never_look_like_applications():
    assert all(sid < 0 for sid, _, _ in SIGN_IN.values()) and portal_for(SIGN_IN["instahyre"][0]) == "instahyre"


def test_the_endpoint_opens_one_session_for_a_known_site(owner_client, monkeypatch):
    started = []

    async def fake_run(portal, sess):
        started.append((portal, sess.app_id))

    app = owner_client.app
    monkeypatch.setattr(app.state.portal_sign_in, "run", fake_run)
    assert owner_client.post("/api/portals/workday/sign-in").status_code == 404
    r = owner_client.post("/api/portals/linkedin/sign-in")
    assert r.status_code == 202 and r.json() == {"id": SIGN_IN["linkedin"][0]}
    assert owner_client.post("/api/portals/naukri/sign-in").status_code == 409  # one live session at a time
    app.state.takeovers.drop(SIGN_IN["linkedin"][0])


async def test_on_the_macs_screen_the_sign_in_outlives_the_phone_leaving_and_still_ends_itself(engine):
    page = LoginPage("about:blank")
    fronted = []

    async def bring_to_front():
        fronted.append(True)
    page.bring_to_front = bring_to_front
    ctx, kicks = Ctx(page, [{"name": "li_at", "value": "old"}]), []
    runner, reg = _runner(engine, ctx, kicks)
    abandoned = []
    sess = TakeoverSession(SIGN_IN["linkedin"][0], "linkedin", fps=100, grace=0.01,
                           on_abandon=lambda: abandoned.append(True))
    reg.add(sess)
    q = sess.subscribe()
    task = asyncio.create_task(runner.run("linkedin", sess))
    await _handed(sess)
    await sess.use_mac_screen()
    sess.unsubscribe(q)  # the phone switched to its screen-sharing app
    await asyncio.sleep(0.05)
    assert abandoned == [] and not sess.ended and fronted == [True]
    ctx.jar = [{"name": "li_at", "value": "fresh"}]  # signed in on the Mac's screen
    await asyncio.wait_for(task, 5)
    assert _health(engine, "linkedin") == "ok" and kicks == ["linkedin"]


async def test_without_the_macs_screen_a_left_sign_in_is_still_abandoned():
    abandoned = []
    sess = TakeoverSession(SIGN_IN["linkedin"][0], "linkedin", grace=0.01, on_abandon=lambda: abandoned.append(True))
    sess.unsubscribe(sess.subscribe())
    await asyncio.sleep(0.05)
    assert abandoned == [True]


def test_mac_screen_endpoint_needs_an_open_session(owner_client, monkeypatch):
    async def fake_run(portal, sess):
        pass

    app = owner_client.app
    monkeypatch.setattr(app.state.portal_sign_in, "run", fake_run)
    assert owner_client.post("/api/takeover/5/mac-screen").status_code == 409  # no take over of that job
    assert owner_client.post(f"/api/takeover/{SIGN_IN['naukri'][0]}/mac-screen").status_code == 409  # none open
    shown = []

    class Shower:
        async def show(self, portal):
            shown.append(portal)
            return True
    monkeypatch.setattr(app.state, "browser", Shower(), raising=False)
    sid = owner_client.post("/api/portals/naukri/sign-in").json()["id"]
    assert owner_client.post(f"/api/takeover/{sid}/mac-screen").status_code == 204
    assert app.state.takeovers.get(sid).mac_screen is True
    assert shown == ["naukri"]  # the robot's hidden Chrome window is brought forward
    app.state.takeovers.drop(sid)
