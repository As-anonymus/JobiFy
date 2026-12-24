from datetime import datetime, timedelta, timezone


def test_home_counts_today_in_kolkata(owner_client, make_application, time_machine):
    time_machine.move_to(datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    make_application(status="applied", events=[("applied", datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))])
    make_application(status="applied", events=[("applied", datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc))])  # 23:30 IST Dec 3
    make_application(status="matched")
    h = owner_client.get("/api/home").json()
    assert h["today"]["applied"] == 1 and h["today"]["needs_review"] == 1
    assert h["worker"]["portals"][0]["portal"] == "naukri" and h["worker"]["portals"][0]["daily_apply_cap"] == 25
    assert [p["portal"] for p in h["worker"]["portals"]] == ["naukri", "workday", "linkedin", "greenhouse", "instahyre", "careers", "linkedin_posts", "indeed"]
    assert h["worker"]["paused"] is False and h["worker"]["portals"][0]["applied_today"] == 1


def test_home_counts_each_job_applied_today_once_the_owners_own_included(owner_client, make_application, time_machine):
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)
    make_application(status="applied", events=[("applied", now)])
    make_application(status="applied", events=[("applied", now - timedelta(hours=1)), ("applied", now)])  # undone and marked again
    assert owner_client.get("/api/home").json()["today"]["applied"] == 2


def test_a_job_marked_as_applied_counts_under_its_own_site(owner_client, session, make_application, time_machine):
    from jobapp.models import Application, ApplicationEvent
    from jobapp.portals.base import SUBMIT_UNCONFIRMED
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)

    def add(portal, *events, handoff=None):
        app = session.get(Application, make_application(status="applied").id)
        app.job.portal, app.job.external_kind = portal, handoff
        session.add_all(ApplicationEvent(application_id=app.id, kind=k, source=s, detail=d, at=now) for k, s, d in events)
        session.commit()
    manual = ("applied", "manual", "")
    add("naukri", manual)
    add("indeed", manual)
    add("linkedin", manual, handoff="greenhouse")  # Greenhouse is the site that would have sent it
    add("linkedin", ("failed", "linkedin", SUBMIT_UNCONFIRMED), manual)  # counted once, as LinkedIn's own
    portals = {p["portal"]: (p["applied_today"], p["applied_by_owner"]) for p in owner_client.get("/api/home").json()["worker"]["portals"]}
    assert portals["naukri"] == (0, 1) and portals["indeed"] == (0, 1) and portals["greenhouse"] == (0, 1)
    assert portals["linkedin"] == (1, 0)


def test_home_mail_replies_and_needs_you(owner_client, make_application, time_machine):
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)
    make_application(status="applied", events=[("mail_sent", now), ("replied", now)])
    f = make_application(status="failed", updated_at=now)
    n = make_application(status="needs_answer", updated_at=now - timedelta(hours=1))
    make_application(status="matched")
    h = owner_client.get("/api/home").json()
    assert h["today"]["mails_sent"] == 1 and h["today"]["replies"] == 1 and h["today"]["needs_review"] == 2
    assert [c["id"] for c in h["needs_you"]] == [f.id, n.id]


def test_home_needs_you_capped_at_ten(owner_client, make_application):
    for _ in range(12):
        make_application(status="failed")
    make_application(status="needs_answer")
    h = owner_client.get("/api/home").json()
    assert len(h["needs_you"]) == 10
    assert h["needs_counts"] == {"failed": 12, "needs_answer": 1}  # all of them, for Skip all


class _Worker:
    def __init__(self, busy):
        self.busy = busy

    def is_scanning(self, portal):
        return portal in self.busy

    def is_applying(self, portal):
        return portal in self.busy

    def kick(self, portal):
        pass

    def halt(self, portal=None):
        pass

    async def stop(self):
        pass


def test_home_reports_scanning_queue_and_wait_reason(owner_client, session, make_application, time_machine):
    from jobapp.models import Application, ApplicationEvent, PortalState

    now = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)  # 11:30 IST
    time_machine.move_to(now)
    make_application(status="queued")
    make_application(status="queued")
    manual = make_application(status="applied", events=[("applied", now)])  # automated, source naukri
    session.add(ApplicationEvent(application_id=manual.id, kind="applied", source="manual", at=now))
    session.get(PortalState, "naukri").last_stats = {"seen": 9, "new": 3}
    session.commit()

    p = owner_client.get("/api/home").json()["worker"]["portals"][0]
    assert p["scanning"] is False and p["applying"] is False  # worker not running (tests)
    assert p["queued"] == 2 and p["queue_wait"] is None and p["last_new"] == 3
    assert p["applied_today"] == 1  # the manual "mark applied" is not an automated apply

    owner_client.app.state.scheduler = _Worker({"naukri"})
    owner_client.app.state.apply_queue = _Worker({"naukri"})
    owner_client.post("/api/pause")
    p = owner_client.get("/api/home").json()["worker"]["portals"][0]
    assert p["scanning"] is True and p["applying"] is True and p["queue_wait"] == "Paused"

    owner_client.post("/api/resume")
    time_machine.move_to(datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc))  # 21:30 IST
    p = owner_client.get("/api/home").json()["worker"]["portals"][0]
    assert p["queue_wait"] == "Outside active hours"

    session.query(Application).filter(Application.status == "queued").update({"status": "skipped"})
    session.commit()
    p = owner_client.get("/api/home").json()["worker"]["portals"][0]
    assert p["queued"] == 0 and p["queue_wait"] is None  # nothing is waiting


def test_home_last_new_defaults_to_zero(owner_client):
    assert owner_client.get("/api/home").json()["worker"]["portals"][0]["last_new"] == 0


def test_home_pipeline_and_new_matches_and_replies_7d(owner_client, session, make_application, time_machine):
    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    time_machine.move_to(now)
    for status in ("applied", "applied", "interview", "offer", "rejected", "rejected", "matched"):
        make_application(status=status)
    old = make_application(status="matched")
    old.created_at = now - timedelta(days=2)
    make_application(status="applied", events=[("replied", now - timedelta(days=1))])
    make_application(status="applied", events=[("replied_probable", now - timedelta(days=6)),
                                               ("replied", now - timedelta(days=8))])
    session.commit()
    h = owner_client.get("/api/home").json()
    assert h["pipeline"] == {"applied": 4, "interview": 1, "offer": 1, "rejected": 2}
    assert h["today"]["new_matches"] == 9 and h["replies_7d"] == 2


def test_home_owner_only(client):
    assert client.get("/api/home").status_code in (401, 403)


def test_home_worker_lists_sources_when_registered(owner_client):
    portals = [p["portal"] for p in owner_client.get("/api/home").json()["worker"]["portals"]]
    assert portals == ["naukri", "workday", "linkedin", "greenhouse", "instahyre", "careers", "linkedin_posts", "indeed"]
