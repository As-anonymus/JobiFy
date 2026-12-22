from datetime import timedelta

from helpers import DETAIL, NOW, posting, spec
from sqlalchemy import select

from jobapp import misses
from jobapp.ingest import select_new_matches, store_match
from jobapp.models import MissedJob, Profile


def _profile(session, **over):
    values = dict(name="DS", keywords=["Data Scientist", "Machine Learning", "GenAI", "LLM"], locations=["Pune"],
                  work_modes=["hybrid", "remote"], job_types=["full_time"], exp_min=2, exp_max=5, min_score=50)
    values.update(over)
    p = Profile(**values)
    session.add(p)
    session.commit()
    return p


def _scan(session, profile, *postings, now=NOW):
    return select_new_matches(session, list(postings), [profile.to_spec()], now)


def test_a_job_filtered_on_every_scan_is_kept_once(session):
    p = _profile(session)
    for h in range(3):
        _scan(session, p, posting("A", location_text="Hyderabad"), now=NOW + timedelta(hours=h))
    row = session.scalars(select(MissedJob)).one()
    assert (row.title, row.first_seen_at, row.last_seen_at) == ("Data Scientist", NOW, NOW + timedelta(hours=2))


def test_jobs_without_the_skills_or_with_a_blocked_word_are_not_kept(session):
    p = _profile(session, block_words=["Sales"])
    _scan(session, p, posting("A", title="Driver", skills=(), location_text="Hyderabad"),
          posting("B", title="Sales Data Scientist", company="B", location_text="Hyderabad"))
    assert session.scalars(select(MissedJob)).all() == []


def test_report_names_the_one_rule_and_suggests_the_change(session):
    p = _profile(session)
    _scan(session, p,
          posting("A", company="A", location_text="Hyderabad"),
          posting("B", company="B", location_text="Hyderabad, Chennai"),
          posting("C", company="C", posted_at=NOW - timedelta(days=5)),
          posting("D", company="D", exp_min=6, exp_max=9),
          posting("E", company="E", location_text="Hyderabad", exp_min=8, exp_max=9))
    got = misses.report(session, NOW)
    assert got["total"] == 5
    assert {r["reason"]: r["count"] for r in got["reasons"]} == {"location": 2, "too_old": 1, "experience": 1, "several": 1}
    by = {s["id"]: s for s in got["suggestions"]}
    assert by[f"{p.id}:locations:Hyderabad"]["gain"] == 2
    assert by[f"{p.id}:locations:Chennai"]["gain"] == 1
    assert by[f"{p.id}:posted_within_days:7"]["gain"] == 1
    assert by[f"{p.id}:exp_max:6"]["gain"] == 1
    assert got["suggestions"][0]["id"] == f"{p.id}:locations:Hyderabad"
    assert {j["company"]: j["reasons"] for j in got["jobs"]}["E"] == ["location", "experience"]


def test_a_city_abroad_is_shown_but_never_suggested(session):
    p = _profile(session)
    _scan(session, p, posting("A", location_text="San Francisco, CA"))
    got = misses.report(session, NOW)
    assert got["total"] == 1 and got["suggestions"] == []


def test_few_keywords_suggests_a_skill_the_jobs_name_and_a_lower_minimum(session):
    p = _profile(session, min_score=60)
    _scan(session, p, posting("A", company="A", skills=("Machine Learning", "PyTorch")),
          posting("B", company="B", skills=("Machine Learning", "PyTorch")))
    by = {s["id"]: s for s in misses.report(session, NOW)["suggestions"]}
    assert by[f"{p.id}:min_score:50"]["gain"] == 2
    assert by[f"{p.id}:keywords:PyTorch"]["gain"] == 2


def test_remote_jobs_named_only_by_their_location(session):
    p = _profile(session)
    _scan(session, p, posting("A", location_text="Work From Home", work_mode=None))
    s = misses.report(session, NOW)["suggestions"]
    assert [x["id"] for x in s] == [f"{p.id}:locations:Remote"]
    misses.apply(session, s[0]["id"], NOW)
    assert "Remote" in session.get(Profile, p.id).locations
    cands, _ = _scan(session, p, posting("A", location_text="Work From Home", work_mode=None))
    assert len(cands) == 1


def test_applying_a_suggestion_changes_only_that_setting(session):
    p = _profile(session)
    _scan(session, p, posting("A", posted_at=NOW - timedelta(days=5)))
    misses.apply(session, f"{p.id}:posted_within_days:7", NOW)
    assert p.posted_within_days == 7 and p.locations == ["Pune"]
    assert misses.report(session, NOW)["total"] == 0  # passes now: the next scan brings it
    assert misses.apply(session, f"{p.id}:posted_within_days:7", NOW) is None
    assert misses.apply(session, f"{p.id}:auto_apply:1", NOW) is None


def test_a_job_that_matches_later_leaves_the_list(session):
    p = _profile(session)
    _scan(session, p, posting("A", location_text="Hyderabad"))
    p.locations = ["Pune", "Hyderabad"]
    session.commit()
    cands, _ = _scan(session, p, posting("A", location_text="Hyderabad"))
    store_match(session, cands[0], DETAIL, NOW)
    assert session.scalars(select(MissedJob)).all() == []


def test_the_same_job_on_two_sites_counts_once_and_old_rows_go(session):
    p = _profile(session)
    _scan(session, p, posting("A", location_text="Hyderabad"), posting("B", portal="indeed", location_text="Hyderabad"))
    assert misses.report(session, NOW)["total"] == 1
    _scan(session, p, posting("C", company="C", location_text="Hyderabad"), now=NOW + timedelta(days=40))
    assert [r.portal_job_id for r in session.scalars(select(MissedJob))] == ["C"]


def test_a_problem_saving_never_costs_the_scan(session, monkeypatch):
    p = _profile(session)
    monkeypatch.setattr(misses, "_save", lambda *a: 1 / 0)
    cands, stats = _scan(session, p, posting("A", location_text="Hyderabad"), posting("B", company="B"))
    assert len(cands) == 1 and stats["filtered"] == 1


def test_api(owner_client, session):
    from jobapp.timeutil import now_utc
    p, now = _profile(session), now_utc()
    _scan(session, p, posting("A", location_text="Hyderabad", posted_at=now), now=now)
    got = owner_client.get("/api/analytics/filtered").json()
    assert got["total"] == 1 and got["jobs"][0]["url"].startswith("https://")
    sid = got["suggestions"][0]["id"]
    r = owner_client.post("/api/analytics/filtered/apply", json={"id": sid})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert owner_client.post("/api/analytics/filtered/apply", json={"id": sid}).status_code == 409


def test_work_from_home_beside_a_city_is_remote_and_comes_first_in_a_tie(session):
    p = _profile(session)
    _scan(session, p, *(posting(str(i), company=str(i), location_text=loc) for i, loc in enumerate(
        ["Chennai,Work From Home", "Gurgaon", "Hyderabad", "Noida", "Remote, US"])))
    ids = [s["id"] for s in misses.report(session, NOW)["suggestions"]]
    assert ids[0] == f"{p.id}:locations:Remote"
    assert next(s for s in misses.report(session, NOW)["suggestions"] if s["id"] == ids[0])["gain"] == 1
    p.locations = ["Pune", "Remote"]
    session.commit()
    got, _ = _scan(session, p, posting("0", company="0", location_text="Chennai,Work From Home", work_mode=None),
                   posting("4", company="4", location_text="Remote, US", work_mode=None))
    assert [c.posting.portal_job_id for c in got] == ["0"]
