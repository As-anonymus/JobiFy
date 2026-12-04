from datetime import timedelta

from helpers import DETAIL, NOW, posting, spec
from jobapp.ingest import dedupe_key, select_new_matches, store_match
from jobapp.portals.base import JobDetail


def test_dedupe_key_normalises():
    assert dedupe_key("Acme Health Pvt. Ltd.", "Data Scientist!") == dedupe_key("ACME HEALTH", "data scientist")
    assert dedupe_key("Acme Health", "Data Scientist") == "acme health|data scientist"


def test_new_match_selected_and_stored(session):
    cands, stats = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)
    assert stats == {"seen": 1, "duplicate": 0, "filtered": 0, "new": 1}
    app = store_match(session, cands[0], JobDetail(description="x", emails=("hr@acme.in",), external_url=None), NOW)
    assert app.status == "matched" and app.job.emails == ["hr@acme.in"] and app.events[0].kind == "matched"
    assert app.events[0].source == "naukri" and app.events[0].at == NOW
    assert app.job.first_seen_at == NOW and app.created_at == NOW and app.updated_at == NOW


def test_skipped_job_not_resurfaced(session):
    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    app.status = "skipped"
    session.commit()
    cands, stats = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW + timedelta(hours=1))
    assert cands == [] and stats["duplicate"] == 1


def test_same_company_title_within_30_days_is_duplicate(session):
    store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    cands, _ = select_new_matches(session, [posting("N2")], [spec(id=1)], NOW + timedelta(days=5))
    assert cands == []


def test_same_company_title_after_30_days_is_new(session):
    store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    later = NOW + timedelta(days=31)
    cands, _ = select_new_matches(session, [posting("N2", posted_at=later)], [spec(id=1)], later)
    assert len(cands) == 1


def test_best_profile_wins(session):
    cands, _ = select_new_matches(session, [posting("N1")], [spec(id=1, keywords=("GenAI",), min_score=0), spec(id=2)], NOW)
    assert cands[0].profile_id == 2


def test_tie_goes_to_lowest_profile_id(session):
    cands, _ = select_new_matches(session, [posting("N1")], [spec(id=2), spec(id=1)], NOW)
    assert cands[0].profile_id == 1


def test_unmatched_is_filtered_and_batch_duplicates_counted(session):
    postings = [posting("N1"), posting("N1"), posting("N2"), posting("N3", title="Chef", company="Other")]
    cands, stats = select_new_matches(session, postings, [spec(id=1)], NOW)
    assert [c.posting.portal_job_id for c in cands] == ["N1"]
    assert stats == {"seen": 4, "duplicate": 2, "filtered": 1, "new": 1}


def test_external_kind_stored(session):
    c = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0]
    app = store_match(session, c, JobDetail(description="x", external_url="https://careers.acme.com/a"), NOW)
    assert app.job.external_kind == "other"


def _stored(session, auto_apply, detail=DETAIL):
    cands, _ = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)
    return store_match(session, cands[0], detail, NOW, auto_apply=auto_apply)


def test_auto_apply_profile_queues_internal_job(session):
    app = _stored(session, True)
    assert app.status == "queued"
    assert [(e.kind, e.source) for e in app.events] == [("matched", "naukri"), ("queued", "auto")]


def test_auto_apply_never_queues_external_job(session):
    app = _stored(session, True, JobDetail(description="x", external_url="https://acme.com/careers/1"))
    assert app.status == "matched" and [e.kind for e in app.events] == ["matched"]


def test_auto_apply_never_queues_a_fallback_detail(session):
    app = _stored(session, True, JobDetail(description="x", complete=False))
    assert app.status == "matched" and [e.kind for e in app.events] == ["matched"]


def test_review_profile_stays_matched(session):
    assert _stored(session, False).status == "matched"


def test_portal_override_false_beats_profile_auto(session):
    from jobapp.models import Profile

    p = Profile(name="DS", auto_apply=True, portal_auto_apply={"naukri": False})
    assert p.auto_apply_for("naukri") is False
    assert p.auto_apply_for("linkedin") is True
    assert Profile(name="x", auto_apply=True, portal_auto_apply={"naukri": None}).auto_apply_for("naukri") is True
    assert _stored(session, p.auto_apply_for("naukri")).status == "matched"
