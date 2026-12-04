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
