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
    assert stats == {"seen": 4, "duplicate": 2, "filtered": 1, "new": 1, "filtered_by": {"keywords": 1}}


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


WD_URL = "https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Pune/Data-Scientist_JR123?source=naukri"


def _wd_posting(**kw):
    return posting("acme:JR123", portal="workday", company="Acme Health", title="Sr Data Scientist",
                   url="https://acme.wd3.myworkdayjobs.com/Careers/job/Pune/Data-Scientist_JR123", **kw)


def test_naukri_workday_redirect_adds_company_source_naukri(session):
    from sqlalchemy import select

    from jobapp.models import WorkdayCompany

    def store(pid, url, **kw):
        company = "Acme Health" if pid == "N1" else pid
        c = select_new_matches(session, [posting(pid, company=company)], [spec(id=1)], NOW)[0][0]
        return store_match(session, c, JobDetail(description="x", external_url=url), NOW, **kw)

    store("N1", WD_URL)
    [co] = session.scalars(select(WorkdayCompany)).all()
    assert (co.host, co.site, co.source, co.name, co.enabled) == (
        "acme.wd3.myworkdayjobs.com", "Careers", "naukri", "Acme Health", True)
    assert co.careers_url == "https://acme.wd3.myworkdayjobs.com/Careers"
    co.name, co.enabled, co.source = "Mine", False, "owner"
    session.commit()
    store("N2", WD_URL.replace("JR123", "JR124"))  # same (host, site): left alone
    session.refresh(co)
    assert len(session.scalars(select(WorkdayCompany)).all()) == 1
    assert (co.name, co.enabled, co.source) == ("Mine", False, "owner")
    store("N3", "https://bad.myworkdayjobs.com/")  # not a careers URL: ignored
    store("N4", "https://example.com/careers")  # other kind: no company
    assert len(session.scalars(select(WorkdayCompany)).all()) == 1


def test_workday_handoff_auto_queues_but_other_external_does_not(session):
    def store(pid, url, **kw):
        c = select_new_matches(session, [posting(pid, company=pid)], [spec(id=1)], NOW)[0][0]
        return store_match(session, c, JobDetail(description="x", external_url=url), NOW, **kw).status

    assert store("N1", WD_URL, auto_apply=True, handoff_auto_apply=True) == "queued"
    assert store("N2", WD_URL, auto_apply=True, handoff_auto_apply=False) == "matched"
    assert store("N3", "https://example.com/x", auto_apply=True, handoff_auto_apply=True) == "matched"
    assert store("N4", None, auto_apply=True, handoff_auto_apply=False) == "queued"


def test_naukri_redirect_and_watch_dedupe(session):
    from jobapp.ingest import already_stored

    def workday_duplicate(sess, url):
        return already_stored(sess, posting("N9", company="Other Co"), JobDetail(description="x", external_url=url), NOW)

    # A Workday job from the watch list is already stored: a Naukri redirect to it is a duplicate
    # (differing locale, query and trailing slash), and so is one matching only by requisition id.
    c = select_new_matches(session, [_wd_posting()], [spec(id=1, keywords=("Data Scientist",))], NOW)[0][0]
    store_match(session, c, JobDetail(description="x"), NOW)
    assert workday_duplicate(session, WD_URL)
    assert workday_duplicate(session, "HTTPS://ACME.wd3.myworkdayjobs.com/Careers/job/Remote/Other-Slug_JR123/")
    assert not workday_duplicate(session, WD_URL.replace("JR123", "JR999"))
    assert not workday_duplicate(session, "https://other.wd3.myworkdayjobs.com/Careers/job/x/DS_JR123")
    assert not workday_duplicate(session, None) and not workday_duplicate(session, "https://example.com/a")


def test_workday_posting_matching_naukri_redirect_is_duplicate(session):
    c = select_new_matches(session, [posting("N1", company="Zed")], [spec(id=1)], NOW)[0][0]
    store_match(session, c, JobDetail(description="x", external_url=WD_URL), NOW)
    cands, stats = select_new_matches(session, [_wd_posting()], [spec(id=1, keywords=("Data Scientist",))], NOW)
    assert cands == [] and stats["duplicate"] == 1
    other = posting("acme:JR777", portal="workday", url="https://acme.wd3.myworkdayjobs.com/Careers/job/x/DS_JR777")
    cands, _ = select_new_matches(session, [other], [spec(id=1)], NOW)
    assert len(cands) == 1


def test_site_identity_is_case_insensitive_for_naukri_upsert(session):
    from sqlalchemy import select

    from jobapp.models import WorkdayCompany

    session.add(WorkdayCompany(name="Mine", careers_url="https://db.wd3.myworkdayjobs.com/DBWebSite",
                               host="db.wd3.myworkdayjobs.com", tenant="db", site="DBWebSite", source="owner"))
    session.commit()
    c = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0]
    store_match(session, c, JobDetail(description="x",
                                      external_url="https://DB.wd3.myworkdayjobs.com/en-US/dbwebsite/job/x/DS_R1"), NOW)
    assert len(session.scalars(select(WorkdayCompany)).all()) == 1


def test_urls_helpers_are_the_single_definition():
    from jobapp.portals.workday.urls import normalise_workday_url, workday_requisition
    assert normalise_workday_url("HTTPS://A.wd3.myworkdayjobs.com/en-US/S/job/x_R1/?q=1#f") == \
        "https://a.wd3.myworkdayjobs.com/S/job/x_R1"
    assert workday_requisition("https://a.wd3.myworkdayjobs.com/S/job/x/Title_JR-9") == ("a", "jr-9")
    assert normalise_workday_url("nonsense") is None and workday_requisition("https://example.com/a_b") is None


def test_store_match_copies_invite_fields(session):
    from jobapp.portals.base import InviteInfo

    inv = InviteInfo(kind="form", source="nvite", form_url="https://forms.gle/a", message="hi", reply_to=None,
                     mail_id="abc123def4567890")
    app = store_match(session, select_new_matches(session, [posting("N1", invite=inv)], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    j = app.job
    assert (j.invite_kind, j.invite_source, j.invite_form_url, j.invite_message, j.invite_reply_to,
            j.invite_mail_id) == ("form", "nvite", "https://forms.gle/a", "hi", None, "abc123def4567890")


def test_store_match_without_invite_leaves_fields_empty(session):
    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    j = app.job
    assert (j.invite_kind, j.invite_source, j.invite_form_url, j.invite_message, j.invite_reply_to) == (
        None, None, None, "", None)


def _invite(id="I1", kind="direct", **kw):
    from jobapp.portals.base import InviteInfo

    return posting(id, invite=InviteInfo(kind, "nvite", "https://f.example/x" if kind == "form" else None,
                                         "Please apply", "hr@acme.in"), **kw)


def test_invite_hard_rules_still_apply(session):
    bad = _invite("I1", title="Intern Data Scientist")
    far = _invite("I2", company="Other Co", location_text="Delhi", work_mode="onsite")
    stats = select_new_matches(session, [bad, far], [spec(id=1, block_words=("intern",))], NOW)[1]
    assert stats["filtered"] == 2 and stats["new"] == 0


def test_invite_ignores_keywords_and_picks_lowest_profile(session):
    p = _invite(title="Plumber", skills=())
    cands, _ = select_new_matches(session, [p], [spec(id=2), spec(id=1)], NOW)
    assert [(c.profile_id, c.match.score) for c in cands] == [(1, 100)]


def test_invite_for_stored_job_marks_existing(session):
    from jobapp.models import Application, ApplicationEvent, SeenPosting
    from sqlalchemy import func, select

    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    for inv in (_invite("N1", kind="form"), _invite("I9")):  # by portal id, then by company+title
        cands, stats = select_new_matches(session, [inv], [spec(id=1)], NOW + timedelta(hours=1))
        assert cands == []
    # first call marked; second sees it already marked
    assert stats["duplicate"] == 1 and "invites_marked" not in stats
    session.refresh(app)
    assert app.job.invite_kind == "form" and app.job.invite_form_url == "https://f.example/x"
    assert [e.kind for e in app.events].count("invited") == 1
    assert session.scalar(select(func.count()).select_from(Application)) == 1
    assert session.scalar(select(func.count()).select_from(SeenPosting)) == 2


def test_invite_marks_by_dedupe_key_and_counts(session):
    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    _, stats = select_new_matches(session, [_invite("I9")], [spec(id=1)], NOW + timedelta(hours=1))
    assert stats["invites_marked"] == 1 and stats["duplicate"] == 1
    assert app.job.invite_message == "Please apply" and app.events[-1].kind == "invited"


def test_invite_for_applied_job_is_plain_duplicate(session):
    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    app.status = "applied"
    session.commit()
    _, stats = select_new_matches(session, [_invite("N1")], [spec(id=1)], NOW)
    assert stats["duplicate"] == 1 and "invites_marked" not in stats
    assert app.job.invite_kind is None and [e.kind for e in app.events] == ["matched"]


def test_form_and_mail_invites_never_queued(session):
    for i, kind in enumerate(("form", "mail", "direct")):
        c = select_new_matches(session, [_invite(f"I{i}", kind=kind, company=f"Co{i}")], [spec(id=1)], NOW)[0][0]
        app = store_match(session, c, DETAIL, NOW, auto_apply=True, handoff_auto_apply=True)
        assert app.job.invite_kind == kind
        assert app.status == ("queued" if kind == "direct" else "matched")


def test_invite_never_marks_post_apply_statuses(session):
    for status in ("applied", "interview", "rejected", "offer"):
        app = store_match(session, select_new_matches(session, [posting("N" + status, company=status)], [spec(id=1)], NOW)[0][0],
                          DETAIL, NOW)
        app.status = status
        session.commit()
        _, stats = select_new_matches(session, [_invite("I1", company=status)], [spec(id=1)], NOW)
        assert "invites_marked" not in stats and app.job.invite_kind is None, status


def test_invite_prefers_markable_application_for_shared_key(session):
    old = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    old.status = "applied"
    session.commit()
    later = NOW + timedelta(days=2)
    from jobapp.ingest import Candidate
    from jobapp.matching import MatchResult
    new = store_match(session, Candidate(posting("N2"), 1, MatchResult(100, ())), DETAIL, later)
    # newest-created is `new`; make the older, applied one the newest to prove status beats recency
    old.created_at = later + timedelta(days=1)
    session.commit()
    _, stats = select_new_matches(session, [_invite("I9")], [spec(id=1)], later)
    assert stats["invites_marked"] == 1 and new.job.invite_kind == "direct" and old.job.invite_kind is None


def test_form_invite_with_workday_redirect_not_handed_off(session):
    c = select_new_matches(session, [_invite("I1", kind="form")], [spec(id=1)], NOW)[0][0]
    wd = JobDetail(description="x", external_url="https://acme.wd3.myworkdayjobs.com/Careers/job/Pune/DS_JR1")
    app = store_match(session, c, wd, NOW, auto_apply=True, handoff_auto_apply=True)
    assert app.job.external_kind == "workday" and app.status == "matched"


def test_absorb_invite_copies_mail_id(session):
    from jobapp.ingest import absorb_invite
    from jobapp.portals.base import InviteInfo

    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    inv = InviteInfo("direct", "pro", None, "Please apply", None, mail_id="0a" * 16)
    assert absorb_invite(session, posting("N1", invite=inv), NOW + timedelta(hours=1)) is True
    assert app.job.invite_mail_id == "0a" * 16


def test_absorb_invite_by_dedupe_key_keeps_job_page_path(session):
    from jobapp.ingest import absorb_invite
    from jobapp.portals.base import InviteInfo

    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    inv = InviteInfo("direct", "pro", None, "Please apply", None, mail_id="0a" * 16)
    # Same company and title, different id space: marked for the label, but the apply stays on the job page.
    assert absorb_invite(session, posting("INVITE-ID", invite=inv), NOW + timedelta(hours=1)) is True
    assert app.job.invite_kind == "direct" and app.job.invite_source == "pro" and app.job.invite_message == "Please apply"
    assert app.job.invite_mail_id is None


def _src_invite(source, age_days, id="P1", **kw):
    from jobapp.portals.base import InviteInfo

    at = None if age_days is None else NOW - timedelta(days=age_days)
    return posting(id, posted_at=at, invite=InviteInfo("direct", source, None, "Please apply", "hr@acme.in"), **kw)


def test_pro_invite_one_day_old_is_stored(session):
    cands, stats = select_new_matches(session, [_src_invite("pro", 1)], [spec(id=1)], NOW)
    assert len(cands) == 1 and stats["new"] == 1


def test_pro_invite_three_days_old_is_filtered(session):
    from jobapp.models import Application, SeenPosting
    from sqlalchemy import func, select

    cands, stats = select_new_matches(session, [_src_invite("pro", 3)], [spec(id=1)], NOW)
    assert cands == [] and stats["filtered"] == 1 and stats["new"] == 0
    assert session.scalar(select(func.count()).select_from(SeenPosting)) == 0
    assert session.scalar(select(func.count()).select_from(Application)) == 0


def test_nvite_three_days_old_is_still_stored(session):
    cands, _ = select_new_matches(session, [_src_invite("nvite", 3)], [spec(id=1)], NOW)
    assert len(cands) == 1


def test_old_pro_invite_does_not_mark_stored_job(session):
    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    _, stats = select_new_matches(session, [_src_invite("pro", 3, id="N1")], [spec(id=1)], NOW + timedelta(hours=1))
    assert stats["filtered"] == 1 and "invites_marked" not in stats
    session.refresh(app)
    assert app.job.invite_kind is None and [e.kind for e in app.events] == ["matched"]


def test_pro_invite_without_date_is_kept(session):
    cands, _ = select_new_matches(session, [_src_invite("pro", None)], [spec(id=1)], NOW)
    assert len(cands) == 1


def test_absorbed_invite_is_remembered_past_the_dedupe_window(session):
    from jobapp.models import Application, SeenPosting
    from sqlalchemy import func, select

    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    inv = _invite("I9")
    select_new_matches(session, [inv], [spec(id=1)], NOW)  # marks
    later = NOW + timedelta(days=31)
    for _ in range(2):  # repeat scans: idempotent
        cands, _ = select_new_matches(session, [inv], [spec(id=1)], later)
        assert cands == []
    assert session.scalar(select(func.count()).select_from(Application)) == 1
    assert session.scalar(select(func.count()).select_from(SeenPosting)) == 1


def test_absorbed_false_invite_is_remembered_too(session):
    from jobapp.models import Application
    from sqlalchemy import func, select

    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    app.status = "applied"
    session.commit()
    inv = _invite("I9")
    assert select_new_matches(session, [inv], [spec(id=1)], NOW)[0] == []
    cands, _ = select_new_matches(session, [inv], [spec(id=1)], NOW + timedelta(days=31))
    assert cands == []
    assert session.scalar(select(func.count()).select_from(Application)) == 1


# --- Apify sources -------------------------------------------------------------------------------

import pytest  # noqa: E402

from jobapp.models import Application, WorkdayCompany  # noqa: E402
from jobapp.portals.base import InviteInfo, found_via_label, portal_label  # noqa: E402
from sqlalchemy import select  # noqa: E402

GH_URL = "https://boards.greenhouse.io/globex/jobs/1234567"
LI_URL = "https://www.linkedin.com/jobs/view/4000000003"
SRC_WD = "https://acme.wd5.myworkdayjobs.com/en-US/External/job/X_R1"


@pytest.fixture
def src_store(session):
    def store(portal, pid, url, **kw):
        auto = kw.pop("auto_apply", True)
        handoff = kw.pop("handoff_auto_apply", False)
        c = select_new_matches(session, [posting(pid, portal=portal, company=pid, found_via=portal, **kw)],
                               [spec(id=1)], NOW)[0][0]
        return store_match(session, c, JobDetail(description="x", external_url=url), NOW,
                           auto_apply=auto, handoff_auto_apply=handoff)

    return store


def test_store_match_never_queues_source_job_without_workday(src_store):
    # auto_apply is True: even so, none of these may queue (no apply adapter for them)
    assert src_store("linkedin", "L1x", GH_URL).status == "matched"  # company site, not Easy Apply
    assert src_store("careers", "C1", GH_URL, handoff_auto_apply=True).status == "matched"
    assert src_store("linkedin", "L2", None).status == "matched"  # external_kind None, still no adapter
    assert src_store("careers", "C2", SRC_WD, handoff_auto_apply=True).status == "queued"
    assert src_store("careers", "C3", SRC_WD, handoff_auto_apply=False).status == "matched"


def test_store_match_queues_linkedin_easy_apply_candidate(src_store):
    app = src_store("linkedin", "EA", LI_URL)
    assert app.job.external_kind == "other" and app.status == "queued"
    assert [e.kind for e in app.events] == ["matched", "queued"]
    assert src_store("linkedin", "EA2", LI_URL, auto_apply=False).status == "matched"  # profile auto-apply off


def test_source_workday_url_upserts_company(src_store, session):
    src_store("careers", "C1", SRC_WD)
    src_store("linkedin", "L1", "https://globex.wd5.myworkdayjobs.com/en-US/Ext/job/Y_R2")
    src_store("careers", "C2", GH_URL)
    rows = {c.tenant: c.source for c in session.scalars(select(WorkdayCompany))}
    assert rows == {"acme": "careers", "globex": "linkedin"}


def test_portal_and_found_via_labels(src_store):
    li = src_store("linkedin", "L1", LI_URL).job
    cw = src_store("careers", "C1", SRC_WD).job
    cg = src_store("careers", "C2", GH_URL).job
    post = src_store("linkedin_posts", "P1", LI_URL).job
    assert portal_label(li) == "LinkedIn"
    assert portal_label(cw) == "Company careers → Workday"
    assert portal_label(cg) == "Company careers → Greenhouse"
    assert portal_label(post) == "LinkedIn post"
    assert found_via_label("linkedin_post") == "LinkedIn post"
    assert found_via_label("linkedin") == "Search"


def test_store_match_queues_a_greenhouse_link_only_when_greenhouse_auto_is_on(src_store, session):
    from jobapp.models import GreenhouseCompany

    assert src_store("careers", "G1", GH_URL, handoff_auto_apply={"greenhouse": True}).status == "queued"
    assert src_store("careers", "G2", GH_URL, handoff_auto_apply={"workday": True}).status == "matched"
    assert src_store("naukri", "G3", GH_URL, handoff_auto_apply={"greenhouse": False}).status == "matched"
    [board] = session.scalars(select(GreenhouseCompany)).all()  # one board, added once
    assert (board.token, board.api_host, board.source) == ("globex", "boards-api.greenhouse.io", "careers")
