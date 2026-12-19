import asyncio

import httpx

from jobapp import handoff_links as hl
from jobapp.portals.base import external_kind


def _http(routes: dict[str, tuple[int, dict | None]]):
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        seen.append(url)
        code, body = routes.get(url, (404, None))
        return httpx.Response(code, json=body) if body is not None else httpx.Response(code)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


def run(coro):
    return asyncio.run(coro)


def test_a_myworkdaysite_link_becomes_the_workday_host():
    url = "https://wd1.myworkdaysite.com/recruiting/wf/WellsFargoJobs/job/Bengaluru-India/Analytics-Manager_R-591251"
    out = hl.workday_from_myworkdaysite(url)
    assert out == "https://wf.wd1.myworkdayjobs.com/WellsFargoJobs/job/Bengaluru-India/Analytics-Manager_R-591251"
    assert external_kind(out) == "workday"
    assert hl.workday_from_myworkdaysite("https://careers.example.com/recruiting/x/y") is None


def test_gh_jid_is_read_even_after_a_second_question_mark():
    assert hl.gh_jid("https://www.okta.com/company/careers/job-listing/?gh_jid=8484338&gh_src=x") == "8484338"
    assert hl.gh_jid("https://careers.celonis.com/x/job-detail?jobId=8198058003?gh_jid=8198058003") == "8198058003"
    assert hl.gh_jid("https://example.com/jobs?id=1") is None


def test_board_guesses_start_with_the_site_name():
    assert hl.board_guesses("https://careers.celonis.com/x", "Celonis")[0] == "celonis"
    assert hl.board_guesses("https://www.five9.com/x", "Five9")[0] == "five9"
    assert "comprinno" in hl.board_guesses("https://x.example.io/", "Comprinno Technologies Pvt. Ltd.")


def test_a_company_page_becomes_the_greenhouse_job_only_when_the_api_confirms_it():
    page = "https://www.okta.com/company/careers/job-listing/?gh_jid=8484338&gh_src=np1"
    http, seen = _http({
        "https://boards-api.greenhouse.io/v1/boards/okta/jobs/8484338":
            (200, {"id": 8484338, "absolute_url": page}),
    })
    out = run(hl.canonical(page, "Okta", http))
    assert out == "https://job-boards.greenhouse.io/okta/jobs/8484338"
    assert external_kind(out) == "greenhouse"
    assert any("job-boards.eu.greenhouse.io" in u for u in seen)  # US board: the EU page did not open


def test_an_eu_board_keeps_its_eu_host():
    page = "https://example-nice.com/careers?gh_jid=5072026101"
    http, _ = _http({
        "https://boards-api.greenhouse.io/v1/boards/nice/jobs/5072026101":
            (200, {"id": 5072026101, "absolute_url": "https://boards.eu.greenhouse.io/nice/jobs/5072026101"}),
    })
    assert run(hl.canonical(page, "NICE", http)) == "https://job-boards.eu.greenhouse.io/nice/jobs/5072026101"


def test_an_unconfirmed_company_page_keeps_its_link():
    page = "https://acme.com/careers?gh_jid=123"
    http, seen = _http({})
    assert run(hl.canonical(page, "Acme Corp", http)) == page
    assert len([u for u in seen if "boards-api" in u]) <= hl.MAX_GUESSES


def test_other_links_make_no_requests():
    http, seen = _http({})
    assert run(hl.canonical("https://careers.arm.com/job/1", "Arm", http)) == "https://careers.arm.com/job/1"
    assert run(hl.canonical(None, "Arm", http)) is None
    assert seen == []


def test_grnh_se_is_a_link_to_follow():
    from jobapp import links
    assert links.needs_resolving("https://grnh.se/o60urlyo1us")
