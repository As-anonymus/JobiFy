from datetime import datetime, timezone

from jobapp.companies import company_key, company_summary, normalize, note_ratings, tags_for
from jobapp.models import Company
from jobapp.portals.base import JobPosting
from jobapp.portals.naukri.parse import parse_search_response

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def test_normalize_drops_punctuation_and_legal_suffixes():
    assert normalize("ALLIANZ SERVICES PRIVATE LIMITED") == "allianz services"
    assert normalize("MAN TRUCK & BUS INDIA PVT. LTD") == "man truck bus india"
    assert normalize("Iitjobs Inc.") == "iitjobs"


def test_key_matches_list_alias_and_longer_names():
    assert company_key("Accenture") == company_key("Accenture in India") == "accenture"
    assert company_key("Deloitte US-India Offices") == "deloitte"
    assert company_key("Merck Sharp & Dohme (MSD)") == "msd"
    assert company_key("HCLTech") == "hcltech"
    assert company_key("Weekday (YC W21)") == "weekday"


def test_ordinary_word_aliases_match_only_whole_name():
    assert company_key("Target") == "target"
    assert company_key("Target Integration Services") == "target integration services"
    assert company_key("Shell Infotech Pvt Ltd") == "shell infotech"


def test_unknown_company_has_no_auto_tags():
    key = company_key("Nucot")
    assert key == "nucot" and tags_for(key, None) == []


def test_tags_hide_removed_auto_and_add_own():
    row = Company(key="accenture", name="Accenture", user_tags=["Dream", "foreign mnc"], removed_tags=["Global 500"])
    assert tags_for("accenture", row) == ["Foreign MNC", "Dream"]


def _posting(company, rating=None, count=None, url=None):
    return JobPosting(portal="naukri", portal_job_id=company, title="DS", company=company,
                      url="https://www.naukri.com/x", posted_at=None, rating=rating, rating_count=count, rating_url=url)


def test_note_ratings_stores_per_company_and_summary_reads_it(session):
    n = note_ratings(session, [_posting("Accenture in India", 3.9, 12000, "https://www.ambitionbox.com/reviews/accenture"),
                               _posting("Nucot")], NOW)
    session.commit()
    assert n == 1
    row = session.query(Company).one()
    assert (row.key, row.name, row.rating, row.rating_count) == ("accenture", "Accenture", 3.9, 12000)
    s = company_summary(session, "Accenture")  # a LinkedIn job at the same company borrows it
    assert s == {"key": "accenture", "rating": 3.9, "rating_count": 12000, "tags": ["Global 500", "Foreign MNC"]}


def test_parse_reads_ambitionbox_rating():
    item = {"jobId": "1", "title": "DS", "companyName": "Omnicom Global Solutions", "jdURL": "/job-listings-x",
            "ambitionBoxData": {"Url": "https://www.ambitionbox.com/reviews/omnicom-reviews?utm_source=naukri",
                                "ReviewsCount": 567, "AggregateRating": "3.4"}}
    bad = dict(item, jobId="2", ambitionBoxData={"AggregateRating": "9", "Url": "https://evil.example/"})
    (p, q), _ = parse_search_response({"jobDetails": [item, bad]})
    assert (p.rating, p.rating_count, p.rating_url) == (3.4, 567, "https://www.ambitionbox.com/reviews/omnicom-reviews")
    assert (q.rating, q.rating_url) == (None, None)


def test_company_api_tags_and_card(owner_client, make_application, session):
    make_application(company="Accenture in India")
    make_application(company="Nucot")
    cards = owner_client.get("/api/review").json()["ready"]
    by_company = {c["job"]["company"]: c["company"] for c in cards}
    assert by_company["Accenture in India"]["tags"] == ["Global 500", "Foreign MNC"]
    assert by_company["Nucot"] == {"key": "nucot", "rating": None, "rating_count": None, "tags": []}

    r = owner_client.get("/api/companies/accenture")
    assert r.status_code == 200 and r.json()["name"] == "Accenture" and len(r.json()["applications"]) == 1

    r = owner_client.put("/api/companies/accenture/tags", json={"user_tags": ["Dream"], "removed_tags": ["Global 500"]})
    assert r.status_code == 200
    assert r.json()["tags"] == ["Foreign MNC", "Dream"] and r.json()["removed_tags"] == ["Global 500"]

    r = owner_client.put("/api/companies/nucot/tags", json={"user_tags": ["Avoid"], "removed_tags": ["Avoid"]})
    assert r.json()["tags"] == ["Avoid"] and r.json()["removed_tags"] == []  # only auto tags can be hidden
    assert owner_client.put("/api/companies/nucot/tags", json={"user_tags": ["x" * 25]}).status_code == 422
    assert owner_client.get("/api/companies/no-such-co").status_code == 404
