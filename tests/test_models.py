from datetime import timezone

import pytest
import sqlalchemy.exc


def test_defaults_seeded(session):
    from jobapp.models import AppSettings, PortalSettings, PortalState, ensure_defaults

    ensure_defaults(session)
    ps = session.get(PortalSettings, "naukri")
    assert (ps.scan_min_minutes, ps.scan_max_minutes, ps.gap_min_seconds, ps.gap_max_seconds,
            ps.daily_apply_cap, ps.active_start, ps.active_end) == (15, 25, 45, 180, 25, "09:00", "21:00")
    assert session.get(PortalSettings, "workday") is not None
    st = session.get(PortalState, "naukri")
    assert (st.health, st.last_error, st.last_stats) == ("ok", "", {})
    app = session.get(AppSettings, 1)
    assert (app.paused, app.daily_mail_cap, app.tailor_enabled) == (False, 15, False)


def test_init_db_seeds_and_is_idempotent(engine):
    from sqlalchemy.orm import Session

    from jobapp import db
    from jobapp.models import PortalSettings

    from jobapp.models import AppSettings, PortalState

    db.init_db(engine)
    db.init_db(engine)
    with Session(engine) as s:
        assert s.query(PortalSettings).count() == 5
        assert s.query(PortalState).count() == 8
        assert s.query(AppSettings).count() == 1


def test_job_unique_per_portal(session, make_job):
    make_job(portal_job_id="X1")
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        make_job(portal_job_id="X1")


def test_profile_defaults(session):
    from jobapp.models import Profile

    p = Profile(name="DS", keywords=["Data Scientist"])
    session.add(p)
    session.flush()
    assert (p.posted_within_days, p.min_score, p.auto_apply, p.portal_auto_apply) == (3, 40, False, {"workday": False, "greenhouse": False, "instahyre": False})
    assert p.block_words == [] and p.archived is False
    session.expire_all()
    assert session.get(Profile, p.id).created_at.tzinfo == timezone.utc


def test_naive_datetime_rejected(session):
    from datetime import datetime

    from jobapp.models import Profile

    session.add(Profile(name="N", created_at=datetime(2026, 1, 1)))
    with pytest.raises(sqlalchemy.exc.StatementError):
        session.flush()
    session.rollback()


def test_application_events_ordered_and_job_link(session, make_job):
    from datetime import datetime, timedelta, timezone

    from jobapp.models import Application, ApplicationEvent

    job = make_job()
    app = Application(job_id=job.id, score=50, matched_keywords=["a"])
    session.add(app)
    session.flush()
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session.add_all([
        ApplicationEvent(application_id=app.id, kind="b", source="t", at=t + timedelta(hours=1)),
        ApplicationEvent(application_id=app.id, kind="a", source="t", at=t),
    ])
    session.flush()
    session.refresh(app)
    assert app.status == "matched"
    assert [e.kind for e in app.events] == ["a", "b"]
    assert app.job is job and job.application is app


def test_application_job_unique(session, make_job):
    from jobapp.models import Application

    job = make_job()
    session.add(Application(job_id=job.id, score=1))
    session.flush()
    session.add(Application(job_id=job.id, score=2))
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        session.flush()


def test_linkedin_settings_seeded(session):
    from jobapp.models import PortalSettings, PortalState, ensure_defaults

    ensure_defaults(session)
    ps = session.get(PortalSettings, "linkedin")
    assert (ps.daily_apply_cap, ps.gap_min_seconds, ps.gap_max_seconds) == (10, 300, 900)
    assert (ps.active_start, ps.active_end) == ("09:00", "21:00")
    assert session.get(PortalState, "linkedin") is not None
    assert session.get(PortalSettings, "naukri").daily_apply_cap == 25  # others keep their defaults


def test_greenhouse_auto_apply_is_off_until_the_owner_turns_it_on():
    from jobapp.models import Profile

    p = Profile(name="p", auto_apply=True, portal_auto_apply={"workday": False})  # a profile from before Greenhouse
    assert p.auto_apply_for("naukri") and not p.auto_apply_for("workday")
    assert not p.auto_apply_for("greenhouse")
    p.portal_auto_apply = {"greenhouse": True}
    assert p.auto_apply_for("greenhouse")


def test_greenhouse_portal_rows_are_seeded(session):
    from jobapp.models import PortalSettings, PortalState, ensure_defaults

    ensure_defaults(session)
    ps = session.get(PortalSettings, "greenhouse")
    assert (ps.daily_apply_cap, ps.gap_min_seconds, ps.gap_max_seconds) == (10, 180, 480)
    assert session.get(PortalState, "greenhouse") is not None


def test_instahyre_starts_in_review_at_15_a_day_3_to_8_minutes_apart(session):
    """Owner's call 2026-12-15: Instahyre applies only after the owner turns it on."""
    from jobapp.models import OFF_UNTIL_SET, PortalSettings, Profile, ensure_defaults
    ensure_defaults(session)
    ps = session.get(PortalSettings, "instahyre")
    assert (ps.daily_apply_cap, ps.gap_min_seconds, ps.gap_max_seconds) == (15, 180, 480)
    assert "instahyre" in OFF_UNTIL_SET
    p = Profile(name="x", auto_apply=True)
    assert not p.auto_apply_for("instahyre")
