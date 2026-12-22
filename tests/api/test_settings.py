from jobapp.models import PortalState

PS_OK = {"scan_min_minutes": 15, "scan_max_minutes": 25, "gap_min_seconds": 45, "gap_max_seconds": 180,
         "daily_apply_cap": 25, "active_start": "09:00", "active_end": "21:00"}


def test_put_portal_settings_validates(owner_client):
    r = owner_client.put("/api/settings/portals/naukri", json={**PS_OK, "scan_min_minutes": 30, "scan_max_minutes": 20})
    assert r.status_code == 422 and "scan_min_minutes must be ≤ scan_max_minutes" in r.text
    assert owner_client.put("/api/settings/portals/workday", json=PS_OK).status_code == 200
    assert owner_client.put("/api/settings/portals/linkedin", json=PS_OK).status_code == 200
    assert owner_client.get("/api/settings/portals/careers").status_code == 404


def test_put_portal_settings_rejects_bad_values(owner_client):
    for bad in ({"scan_min_minutes": 0}, {"daily_apply_cap": 201}, {"daily_apply_cap": 0},
                {"gap_min_seconds": 200}, {"active_start": "9am"}, {"active_start": "25:00"},
                {"active_start": "21:00", "active_end": "09:00"}, {"active_start": "09:00", "active_end": "09:00"}):
        assert owner_client.put("/api/settings/portals/naukri", json={**PS_OK, **bad}).status_code == 422, bad


def test_portal_settings_roundtrip(owner_client):
    assert owner_client.get("/api/settings/portals/naukri").json() == {"portal": "naukri", **PS_OK}
    owner_client.put("/api/settings/portals/naukri", json={**PS_OK, "daily_apply_cap": 10})
    assert owner_client.get("/api/settings/portals/naukri").json()["daily_apply_cap"] == 10


def test_app_settings(owner_client):
    first = owner_client.get("/api/settings/app").json()
    assert {k: first[k] for k in ("paused", "daily_mail_cap", "tailor_enabled", "owner_name")} == {
        "paused": False, "daily_mail_cap": 15, "tailor_enabled": False, "owner_name": ""}
    second = owner_client.put("/api/settings/app", json={"daily_mail_cap": 20, "tailor_enabled": True}).json()
    assert {k: second[k] for k in ("paused", "daily_mail_cap", "tailor_enabled", "owner_name")} == {
        "paused": False, "daily_mail_cap": 20, "tailor_enabled": True, "owner_name": ""}
    for bad in ({"daily_mail_cap": 0, "tailor_enabled": True}, {"daily_mail_cap": 101, "tailor_enabled": True}):
        assert owner_client.put("/api/settings/app", json=bad).status_code == 422


def test_pause_resume(owner_client):
    assert owner_client.post("/api/pause").status_code == 204
    assert owner_client.get("/api/settings/app").json()["paused"] is True
    assert owner_client.post("/api/resume").status_code == 204
    assert owner_client.get("/api/settings/app").json()["paused"] is False


def test_login_ok_resets_health(owner_client, session):
    st = session.get(PortalState, "naukri")
    st.health, st.last_error = "needs_login", "x"
    session.commit()
    assert owner_client.post("/api/portals/naukri/login-ok").status_code == 204
    session.refresh(st)
    assert st.health == "ok" and st.last_error == ""


def test_scan_endpoint(owner_client):
    app = owner_client.app

    class Stub:
        def __init__(self):
            self.calls = []

        def scan_now(self, portal):
            self.calls.append(portal)
            return self.reason

        async def stop(self):
            pass

    assert owner_client.post("/api/portals/bogus/scan").status_code == 404
    assert owner_client.post("/api/portals/naukri/scan").status_code == 503
    app.state.scheduler = stub = Stub()
    stub.reason = "started"
    r = owner_client.post("/api/portals/naukri/scan")
    assert r.status_code == 202 and r.json() == {"started": True, "reason": "started"}
    assert stub.calls == ["naukri"]
    for portal in ("linkedin", "careers", "linkedin_posts"):  # the Apify sources scan on demand too
        assert owner_client.post(f"/api/portals/{portal}/scan").status_code == 202
    assert stub.calls[1:] == ["linkedin", "careers", "linkedin_posts"]
    stub.reason = "paused"
    assert owner_client.post("/api/portals/naukri/scan").json() == {"started": False, "reason": "paused"}


class _Queue:
    def __init__(self):
        self.kicks = []

    def kick(self, portal):
        self.kicks.append(portal)

    async def stop(self):
        pass


def test_resume_and_login_ok_kick_apply_queue(owner_client):
    owner_client.post("/api/resume")  # no queue (worker disabled): still fine
    owner_client.app.state.apply_queue = queue = _Queue()
    owner_client.post("/api/pause")
    assert queue.kicks == []
    assert owner_client.post("/api/resume").status_code == 204
    assert queue.kicks == ["naukri", "workday", "greenhouse", "instahyre", "linkedin"]  # (other sources have no apply queue)
    assert owner_client.post("/api/portals/naukri/login-ok").status_code == 204
    assert queue.kicks == ["naukri", "workday", "greenhouse", "instahyre", "linkedin", "naukri"]


def test_settings_require_owner(client):
    assert client.get("/api/settings/app").status_code in (401, 403)
    assert client.post("/api/pause").status_code in (401, 403)


def test_resume_and_login_ok_clear_a_stopped_portal_and_kick(owner_client, session):
    owner_client.app.state.apply_queue = queue = _Queue()
    for path in ("/api/resume", "/api/portals/naukri/login-ok"):
        st = session.get(PortalState, "naukri")
        st.health, st.last_error = "error", "Stopped after 3 failures in a row: Unexpected error: x"
        session.commit()
        assert owner_client.post(path).status_code == 204
        session.refresh(st)
        assert st.health == "ok" and st.last_error == ""
    assert queue.kicks == ["naukri", "workday", "greenhouse", "instahyre", "linkedin", "naukri"]


def test_resume_leaves_needs_login(owner_client, session):
    st = session.get(PortalState, "naukri")
    st.health, st.last_error = "needs_login", "x"
    session.commit()
    owner_client.post("/api/resume")
    session.refresh(st)
    assert st.health == "needs_login"


def test_linkedin_pacing_defaults_and_login_ok(owner_client, session):
    got = owner_client.get("/api/settings/portals/linkedin").json()
    assert (got["daily_apply_cap"], got["gap_min_seconds"], got["gap_max_seconds"]) == (10, 300, 900)
    st = session.get(PortalState, "linkedin")
    st.health, st.last_error = "needs_login", "x"
    session.commit()
    assert owner_client.post("/api/portals/linkedin/login-ok").status_code == 204
    session.refresh(st)
    assert st.health == "ok"


def test_a_source_cards_resume_clears_only_that_sources_apply_stop_and_kicks_it(owner_client, session):
    owner_client.app.state.apply_queue = queue = _Queue()
    for portal in ("naukri", "workday"):
        st = session.get(PortalState, portal)
        st.health, st.last_error = "error", "Stopped after 3 failures in a row: A button couldn't be clicked"
    session.commit()
    assert owner_client.post("/api/portals/naukri/resume").status_code == 204
    naukri, workday = session.get(PortalState, "naukri"), session.get(PortalState, "workday")
    session.refresh(naukri), session.refresh(workday)
    assert (naukri.health, naukri.last_error) == ("ok", "")
    assert workday.health == "error"  # another source's stop is its own business
    assert queue.kicks == ["naukri"]


def test_a_source_cards_resume_leaves_a_scan_error_and_a_login_wall(owner_client, session):
    st = session.get(PortalState, "naukri")
    for health, error in (("error", "Scan timed out"), ("needs_login", "Naukri login required")):
        st.health, st.last_error = health, error
        session.commit()
        owner_client.post("/api/portals/naukri/resume")
        session.refresh(st)
        assert (st.health, st.last_error) == (health, error)


def test_try_again_clears_the_error_and_the_drops_holds_only(owner_client, session):
    from datetime import datetime, timedelta, timezone

    from jobapp.models import WorkdayCompany

    later = datetime.now(timezone.utc) + timedelta(hours=3)
    rows = [WorkdayCompany(name=n, careers_url=f"https://{n}.wd3.myworkdayjobs.com/x", host=f"{n}.wd3.myworkdayjobs.com",
                           tenant=n, site="x", fail_streak=2, next_scan_at=later, last_error=e)
            for n, e in (("a", "navigation failed: net::ERR_X"), ("b", "HTTP 429 (rate limited or blocked)"))]
    session.add_all(rows)
    st = session.get(PortalState, "workday")
    st.health, st.last_error = "error", "All Workday companies failed"
    session.commit()

    class Sched:
        def scan_now(self, portal):
            return "started"

    owner_client.app.state.scheduler, owner_client.app.state.apply_queue = Sched(), _Queue()
    r = owner_client.post("/api/portals/workday/retry")
    owner_client.app.state.scheduler = None
    assert r.status_code == 202 and r.json() == {"started": True, "reason": "started"}
    session.expire_all()
    assert session.get(PortalState, "workday").health == "ok"
    assert rows[0].next_scan_at is None and rows[0].fail_streak == 0
    assert rows[1].fail_streak == 2 and rows[1].next_scan_at is not None  # the site asked us to slow down
    assert owner_client.app.state.apply_queue.kicks == ["workday"]


def test_try_again_never_clears_a_login_wall(owner_client, session):
    st = session.get(PortalState, "naukri")
    st.health, st.last_error = "needs_login", "x"
    session.commit()
    assert owner_client.post("/api/portals/naukri/retry").status_code == 202
    session.refresh(st)
    assert st.health == "needs_login"
    assert owner_client.post("/api/portals/nope/retry").status_code == 404
