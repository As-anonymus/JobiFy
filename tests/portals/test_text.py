from jobapp.portals.text import extract_emails, parse_exp_range, parse_work_mode


def test_extract_emails_filters_noreply():
    assert extract_emails("<p>Mail HR@Acme.in or noreply@acme.in, also hr@acme.in</p>") == ("hr@acme.in",)


def test_extract_emails_drops_portal_domains():
    assert extract_emails("a@naukri.com b@infoedge.com no-reply@x.in donotreply@x.in c@x.in") == ("c@x.in",)


def test_parse_exp_range():
    assert parse_exp_range("3-5 Yrs") == (3, 5)
    assert parse_exp_range("3 - 5 years") == (3, 5)
    assert parse_exp_range("3\u20135 Yrs") == (3, 5)
    assert parse_exp_range("3 to 5 years") == (3, 5)
    assert parse_exp_range("Fresher") == (0, 0)
    assert parse_exp_range("5+ Yrs") == (5, None)
    assert parse_exp_range("") == (None, None)
    assert parse_exp_range("n/a") == (None, None)


def test_work_mode():
    assert parse_work_mode("Pune") is None
    assert parse_work_mode("Hybrid - Pune") == "hybrid"
    assert parse_work_mode("Remote") == "remote"
    assert parse_work_mode("Work from home") == "remote"


def test_experience_with_a_few_more_words_before_experience():
    """LinkedIn descriptions, 2026-12-16: four or five words between "years" and "experience"."""
    from jobapp.portals.text import exp_from_text
    assert exp_from_text("- 2 to 4 years of relevant Data Science experience.") == (2, 4)
    assert exp_from_text("What You'll Need - 3+ years of p roven working experience as a data scientist") == (3, None)
    assert exp_from_text("Cyncly brings over 30 years of experience to deliver more value") == (None, None)
