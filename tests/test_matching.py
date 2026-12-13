from datetime import timedelta

from jobapp.matching import _allowed, evaluate
from jobapp.models import Profile
from jobapp.portals.naukri.parse import parse_search_response

from helpers import NOW, load, posting, spec


def test_live_naukri_postings_pass_full_time_filter():
    postings, _ = parse_search_response(load("live_search.json"))
    assert postings
    assert all(_allowed(p.job_type, ("full_time",)) for p in postings)


def test_good_match_scores():
    r = evaluate(posting(), spec(), NOW)
    assert r.score == 50 and r.matched_keywords == ("Data Scientist", "Machine Learning")


def test_block_word_in_title_rejects():
    assert evaluate(posting(title="Data Scientist - Sales Analytics"), spec(block_words=("Sales",)), NOW) is None


def test_block_word_in_description_only_passes():
    assert evaluate(posting(description="work with sales team"), spec(block_words=("Sales",)), NOW) is not None


def test_skip_company():
    assert evaluate(posting(company="Initech Global Health Ltd"), spec(skip_companies=("Initech Global",)), NOW) is None


def test_skip_company_normalizes_punctuation():
    assert evaluate(posting(company="Initech-Global, Health"), spec(skip_companies=("initech global",)), NOW) is None


def test_too_old_rejected():
    assert evaluate(posting(posted_at=NOW - timedelta(days=4)), spec(posted_within_days=3), NOW) is None


def test_unknown_posted_at_passes():
    assert evaluate(posting(posted_at=None), spec(), NOW) is not None


def test_office_rejected_when_only_remote_hybrid():
    assert evaluate(posting(work_mode="office"), spec(), NOW) is None


def test_unknown_mode_passes():
    assert evaluate(posting(work_mode=None), spec(), NOW) is not None


def test_job_type_and_company_type_filters():
    assert evaluate(posting(job_type="Contract"), spec(job_types=("full time",)), NOW) is None
    assert evaluate(posting(job_type="Full Time"), spec(job_types=("full time",)), NOW) is not None
    assert evaluate(posting(company_type="Startup"), spec(company_types=("Corporate",)), NOW) is None
    assert evaluate(posting(company_type=None), spec(company_types=("Corporate",)), NOW) is not None


def test_location_mismatch_rejected():
    assert evaluate(posting(location_text="Chennai", work_mode=None), spec(), NOW) is None


def test_empty_location_text_passes():
    assert evaluate(posting(location_text="", work_mode=None), spec(), NOW) is not None


def test_remote_posting_passes_when_remote_listed():
    assert evaluate(posting(location_text="Remote", work_mode="remote"), spec(), NOW) is not None


def test_remote_posting_elsewhere_rejected_when_remote_not_listed():
    assert evaluate(posting(location_text="Chennai", work_mode="remote"), spec(locations=("Pune",)), NOW) is None


def test_experience_no_overlap_rejected():
    assert evaluate(posting(exp_min=8, exp_max=12), spec(exp_min=2, exp_max=5), NOW) is None


def test_experience_overlap_passes():
    assert evaluate(posting(exp_min=4, exp_max=8), spec(exp_min=2, exp_max=5), NOW) is not None


def test_experience_read_from_the_description_when_the_portal_gives_none():
    # Seen live: LinkedIn jobs carry no range; ARA's description says "Experience - 10-14 Years".
    p = posting(exp_min=None, exp_max=None, description="Python LLM. Location : Pune Experience - 10-14 Years Notice")
    assert evaluate(p, spec(exp_min=2, exp_max=6), NOW) is None
    p = posting(exp_min=None, exp_max=None, description="Python LLM. 4+ years of experience building ML systems")
    assert evaluate(p, spec(exp_min=2, exp_max=6), NOW) is not None


def test_description_raises_an_understated_portal_minimum():
    p = posting(exp_min=1, exp_max=6, description="Python LLM. Experience: 8-10 years in analytics")
    assert evaluate(p, spec(exp_min=2, exp_max=6), NOW) is None


def test_unrelated_years_in_a_description_are_ignored():
    from jobapp.portals.text import exp_from_text

    assert exp_from_text("We have 25+ years of history. Experience with Python.") == (None, None)
    # a lone figure above 20 lost its dash (seen live on TE Connectivity: "68 years of experience")
    assert exp_from_text("Desired profile: 68 years of experience") == (6, 8)
    assert exp_from_text("Experience: 1014 years") == (10, 14)
    assert exp_from_text("Experience: 812 yrs") == (8, 12)
    assert exp_from_text("25+ years of experience") == (25, None)
    assert exp_from_text("for 4 to 27 years experience across levels") == (4, 27)


def test_below_min_score_rejected():
    assert evaluate(posting(title="Analyst", skills=(), description=""), spec(), NOW) is None


def test_whole_word_only():
    assert evaluate(posting(title="Data Scientist", skills=(), description="ALLM tools"), spec(keywords=("LLM",), min_score=1), NOW) is None


def test_keyword_with_symbols_and_case():
    r = evaluate(posting(title="C++ developer", skills=(), description=""), spec(keywords=("c++",), min_score=1), NOW)
    assert r.matched_keywords == ("c++",)


def test_profile_to_spec(session):
    p = Profile(name="DS", keywords=["a", "b"], locations=["Pune"], exp_min=2, min_score=50)
    session.add(p)
    session.commit()
    s = p.to_spec()
    assert s.id == p.id and s.name == "DS"
    assert s.keywords == ("a", "b") and s.locations == ("Pune",) and s.block_words == ()
    assert s.exp_min == 2 and s.posted_within_days == 3 and s.min_score == 50


def test_score_denominator_capped_at_five():
    kws = tuple(f"kw{i}" for i in range(10))
    r = evaluate(posting(title="kw0 kw1", skills=(), description=""), spec(keywords=kws, min_score=1), NOW)
    assert r.score == 40


def test_single_keyword_hit_scores_100():
    r = evaluate(posting(title="LLM engineer", skills=(), description=""), spec(keywords=("llm",), min_score=1), NOW)
    assert r.score == 100


def test_score_never_exceeds_100():
    kws = tuple(f"kw{i}" for i in range(8))
    r = evaluate(posting(title=" ".join(kws), skills=(), description=""), spec(keywords=kws, min_score=1), NOW)
    assert r.score == 100


def test_stray_location_entries_never_match():
    p = posting(location_text="Startup - Pune")
    assert evaluate(p, spec(locations=("Startup", "Mumbai"), min_score=1, keywords=("data scientist",)), NOW) is None
    assert evaluate(p, spec(locations=("Startup - Pune", "Mumbai"), min_score=1, keywords=("data scientist",)), NOW) is None


def test_ctc_below_minimum_rejected():
    assert evaluate(posting(salary_text="12-18 Lacs PA"), spec(min_ctc_lpa=20), NOW) is None


def test_ctc_range_reaching_minimum_passes():
    assert evaluate(posting(salary_text="12-18 Lacs PA"), spec(min_ctc_lpa=15), NOW) is not None


def test_ctc_not_disclosed_always_passes():
    assert evaluate(posting(salary_text="Not disclosed"), spec(min_ctc_lpa=40), NOW) is not None


def test_unparseable_ctc_passes():
    assert evaluate(posting(salary_text="Best in industry"), spec(min_ctc_lpa=40), NOW) is not None


def test_no_minimum_ignores_ctc():
    assert evaluate(posting(salary_text="1-2 Lacs PA"), spec(), NOW) is not None


def test_all_stray_locations_mean_no_location_filter():
    p = posting(location_text="Pune")
    r = evaluate(p, spec(locations=("Foreign MNC - Indian MNC - Startup", "Startup"), min_score=1, keywords=("data scientist",)), NOW)
    assert r is not None


def _invite_posting(**kw):
    from jobapp.portals.base import InviteInfo

    return posting("I1", invite=InviteInfo("direct", "nvite", None, "hi", None), **kw)


def test_evaluate_hard_rules_skips_keywords_and_recency():
    from jobapp.matching import evaluate_hard_rules

    p = posting("I1", title="Plumber", skills=(), posted_at=NOW - timedelta(days=60), work_mode="onsite",
                exp_min=20, exp_max=25)
    assert evaluate(p, spec(), NOW) is None
    m = evaluate_hard_rules(p, spec())
    assert m is not None and m.score == 100 and m.matched_keywords == ()


def test_evaluate_hard_rules_applies_block_skip_location_ctc():
    from jobapp.matching import evaluate_hard_rules

    assert evaluate_hard_rules(posting(title="Intern Data Scientist"), spec(block_words=("intern",))) is None
    assert evaluate_hard_rules(posting(), spec(skip_companies=("acme",))) is None
    assert evaluate_hard_rules(posting(location_text="Delhi", work_mode="onsite"), spec()) is None
    assert evaluate_hard_rules(posting(salary_text="3-5 Lacs PA"), spec(min_ctc_lpa=10)) is None
    assert evaluate_hard_rules(posting(salary_text="Not disclosed"), spec(min_ctc_lpa=10)) is not None


def _loc_match(profile_loc: str, text: str) -> bool:
    return evaluate(posting(location_text=text, work_mode=None), spec(locations=(profile_loc,)), NOW) is not None


def test_bangalore_profile_matches_bengaluru_text():
    assert _loc_match("bangalore", "Hyderabad, Bengaluru")


def test_bengaluru_profile_matches_bangalore_text():
    assert _loc_match("bengaluru", "Bangalore")


def test_city_aliases_gurgaon_delhi_mumbai():
    assert _loc_match("gurgaon", "Gurugram")
    assert _loc_match("delhi", "Delhi / NCR")
    assert _loc_match("Mumbai", "Bombay")


def test_city_alias_does_not_match_inside_other_words():
    assert not _loc_match("pune", "Punediff Tech Park, Chennai")
    assert not _loc_match("delhi", "Newdelhi Heights")
    assert not _loc_match("bangalore", "Chennai")


def test_hard_rules_use_city_aliases():
    from jobapp.matching import evaluate_hard_rules

    assert evaluate_hard_rules(posting(location_text="Bengaluru", work_mode=None), spec(locations=("Bangalore",))) is not None
    assert evaluate_hard_rules(posting(location_text="Chennai", work_mode=None), spec(locations=("Bangalore",))) is None


def test_workday_n_locations_is_an_unknown_location():
    from helpers import posting, spec
    from jobapp.matching import _location_ok
    assert _location_ok(posting(location_text="2 Locations"), spec().locations)
    assert not _location_ok(posting(location_text="Delhi"), spec().locations)


def test_reject_reason_names_the_first_failing_rule():
    from helpers import NOW, posting, spec
    from jobapp.matching import reject_reason
    s = spec()
    assert reject_reason(posting(), s, NOW) is None
    assert reject_reason(posting(location_text="Delhi"), s, NOW) == "location"
    assert reject_reason(posting(title="Analyst", skills=()), s, NOW) == "keywords"
    assert reject_reason(posting(title="Analyst", skills=()), s, NOW, check_score=False) is None
    assert reject_reason(posting(work_mode="office"), s, NOW) == "work_mode"


def test_keyword_matches_a_synonym_in_the_job():
    r = evaluate(posting(title="ML Engineer", skills=(), description="build models"),
                 spec(keywords=("Machine Learning",), min_score=1), NOW)
    assert r is not None and r.matched_keywords == ("Machine Learning",)


def test_short_keyword_matches_the_long_name():
    r = evaluate(posting(title="Engineer", skills=("PySpark",), description=""),
                 spec(keywords=("Spark",), min_score=1), NOW)
    assert r is not None and r.matched_keywords == ("Spark",)


def test_keyword_outside_the_skill_list_matches_as_before():
    assert evaluate(posting(title="Engineer", skills=(), description="zeppelin notebooks"),
                    spec(keywords=("zeppelin",), min_score=1), NOW) is not None
    assert evaluate(posting(title="Engineer", skills=(), description="nothing here"),
                    spec(keywords=("zeppelin",), min_score=1), NOW) is None


def test_synonym_is_a_whole_word_only():
    # "ml" inside "html" is not machine learning
    assert evaluate(posting(title="Engineer", skills=(), description="html pages"),
                    spec(keywords=("Machine Learning",), min_score=1), NOW) is None


def test_skill_names_groups():
    from jobapp.skills import skill_names
    assert "ml" in skill_names("Machine Learning") and "machine learning" in skill_names("ML")
    assert skill_names("zeppelin") == ("zeppelin",)
