"""Browser tests for the Instahyre robot: a throwaway headless Chrome over the scrubbed fixtures. Every request
is answered by context.route; Chrome runs behind a dead proxy, so nothing can reach live Instahyre."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from playwright.async_api import async_playwright

from jobapp.matching import ProfileSpec
from jobapp.portals.base import PortalNeedsLogin
from jobapp.portals.instahyre.adapter import InstahyreAdapter
from jobapp.portals.instahyre.parse import BASE, feed_path
from helpers import FIXTURES, no_sleep

pytestmark = pytest.mark.browser

FEED = json.loads((FIXTURES / "instahyre" / "feed_page.json").read_text())
DETAIL = json.loads((FIXTURES / "instahyre" / "job_detail.json").read_text())
JOB_URL = f"{BASE}/job-442770-data-scientist-at-zoomcar-bangalore/"
INBOX = {"objects": [{"id": 111, "job_id": 4242, "opportunity_id": 9000001, "job_title": "Acme Games - Data Scientist",
                       "latest_message": "Riya: Hi", "latest_msg_at": "Dec 18"}], "meta": {"next": None}}
CONV_MESSAGES = {"objects": [{"id": 501, "is_owner": False, "subject": "Hi", "from_user": {"full_name": "Riya Recruiter"},
                              "content_html": '<div>Fill this</div><a href="https://www.instahyre.com/questionnaire/1/2">open</a>',
                              "created_at_date_time": "2026-12-18T18:08:28+00:00"}]}
PAGE = "<html><head><title>{title}</title></head><body>{body}</body></html>"
APPLY_PAGE = PAGE.format(title="Data Scientist job at Zoomcar - Instahyre", body="""
<h1>Data Scientist</h1>
<button class="btn-filled btn-md" onclick="fetch('/api/v1/candidate_opportunities/candidate_matching/apply',
  {method: 'POST', headers: {'Content-Type': 'application/json'},
   body: JSON.stringify({job_id: 442770, is_interested: true})})">Apply now</button>""")


@pytest.fixture
async def site():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome", headless=True, proxy={"server": "http://127.0.0.1:9"},
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"])
        ctx = await browser.new_context()
        await ctx.new_page()
        state = SimpleNamespace(ctx=ctx, pages={}, apply_status=200, applied=[], api_status=200,
                                apply_delay=0.0, after_apply={})

        async def handle(route):
            req = route.request
            url = req.url
            if "/candidate_matching/apply" in url and req.method == "POST":
                state.applied.append(json.loads(req.post_data or "{}"))
                state.pages.update(state.after_apply)  # the job page as Instahyre shows it after the apply
                if state.apply_delay:
                    await asyncio.sleep(state.apply_delay)  # the answer comes too late
                return await route.fulfill(status=state.apply_status, json={"success": state.apply_status == 200})
            if "/api/v1/candidate_opportunities/candidate_matching" in url:
                if state.api_status != 200:
                    return await route.fulfill(status=state.api_status, json={})
                if url.endswith("offset=0"):
                    return await route.fulfill(json={**FEED, "meta": {**FEED["meta"], "next": feed_path(10)}})
                return await route.fulfill(json={"objects": [], "meta": {"next": None}})
            if "/api/v1/inbox_page/candidate_conversation" in url:
                return await route.fulfill(status=state.api_status, json=INBOX)
            if "/api/v1/resume_modal/emails/message?conv_id=111" in url:
                return await route.fulfill(json=CONV_MESSAGES)
            if url.startswith(f"{BASE}/candidate/inbox/"):
                return await route.fulfill(content_type="text/html", body=PAGE.format(title="Inbox - Instahyre", body=""))
            if "/api/v1/employer_public_jobs/442770" in url:
                return await route.fulfill(json=DETAIL)
            if "/api/v1/employer_public_jobs/" in url:
                return await route.fulfill(status=404, json={})
            path = url.removeprefix(BASE).split("?")[0]
            if path in state.pages:
                return await route.fulfill(content_type="text/html", body=state.pages[path])
            if path.startswith("/candidate/opportunities/"):
                return await route.fulfill(content_type="text/html", body=PAGE.format(title="Opportunities - Instahyre", body=""))
            await route.abort()

        await ctx.route("**/*", handle)
        try:
            yield state
        finally:
            await ctx.close()
            await browser.close()


class OneContext:
    def __init__(self, ctx):
        self.ctx = ctx

    async def context(self, portal):
        return self.ctx


def adapter(site) -> InstahyreAdapter:
    return InstahyreAdapter(OneContext(site.ctx), sleep=no_sleep)


def profile(**kw) -> ProfileSpec:
    return ProfileSpec(**{"id": 1, "name": "p", "keywords": ("data scientist", "python"), "locations": ("bangalore",), **kw})


def job(url=JOB_URL):
    return SimpleNamespace(url=url, portal_job_id="442770", portal="instahyre")


async def test_discover_reads_every_feed_page_and_the_details_of_jobs_that_pass_the_filters(site):
    jobs = await adapter(site).discover(profile())
    assert [j.portal_job_id for j in jobs] == ["446552", "442770", "446122"]
    zoomcar = jobs[1]
    assert (zoomcar.exp_min, zoomcar.exp_max) == (2, 5) and "Data Scientist" in zoomcar.description
    assert jobs[0].exp_min is None  # its detail was not found: the feed entry stands


async def test_discover_leaves_jobs_outside_the_profile_without_details(site):
    jobs = await adapter(site).discover(profile(locations=("pune",)))
    assert all(j.exp_min is None for j in jobs)


async def test_a_signed_out_feed_is_a_login_wall(site):
    site.api_status = 401
    with pytest.raises(PortalNeedsLogin):
        await adapter(site).discover(profile())


async def test_apply_clicks_apply_now_and_is_applied_when_instahyre_accepts(site):
    site.pages["/job-442770-data-scientist-at-zoomcar-bangalore/"] = APPLY_PAGE
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "applied", result.reason
    assert site.applied == [{"job_id": 442770, "is_interested": True}]


async def test_apply_refused_by_instahyre_is_a_failure_with_a_screenshot(site):
    site.pages["/job-442770-data-scientist-at-zoomcar-bangalore/"] = APPLY_PAGE
    site.apply_status = 500
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "failed" and "HTTP 500" in result.reason and result.screenshot


async def test_a_job_already_applied_is_applied_without_a_click(site):
    site.pages["/job-442770-data-scientist-at-zoomcar-bangalore/"] = PAGE.format(
        title="Data Scientist job", body='<button class="btn-filled" disabled>Applied</button>')
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "applied" and site.applied == []


async def test_a_job_page_that_sends_to_sign_in_is_a_login_wall(site):
    site.pages["/job-442770-data-scientist-at-zoomcar-bangalore/"] = PAGE.format(
        title="Instahyre", body="<script>location.href='/login/?next=/job-442770/'</script>")
    site.pages["/login/"] = PAGE.format(title="Login - Instahyre", body="<form></form>")
    with pytest.raises(PortalNeedsLogin):
        await adapter(site).apply(job(), bank=None)


async def test_no_apply_button_is_a_failure(site):
    site.pages["/job-442770-data-scientist-at-zoomcar-bangalore/"] = PAGE.format(title="Data Scientist job", body="<p>x</p>")
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "failed" and result.reason == "Apply button not found"


# --- A click that sends nothing is clicked once more; one that was sent is never clicked again ---

APPLY_PATH = "/job-442770-data-scientist-at-zoomcar-bangalore/"
LATE_HANDLER = PAGE.format(title="Data Scientist job", body="""
<button id="go">Apply now</button>
<script>let n = 0; document.getElementById('go').onclick = () => { if (++n < 2) return;
  fetch('/api/v1/candidate_opportunities/candidate_matching/apply', {method: 'POST',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({job_id: 442770, is_interested: true})}); };
</script>""")
DEAD_BUTTON = PAGE.format(title="Data Scientist job", body="<button>Apply now</button>")
APPLIED_PAGE = PAGE.format(title="Data Scientist job", body='<button class="btn-filled" disabled>Applied</button>')


@pytest.fixture
def quick(monkeypatch):
    from jobapp.portals.instahyre import adapter as mod
    monkeypatch.setattr(mod, "APPLY_RESPONSE_MS", 1500)


async def test_a_click_that_sent_nothing_is_clicked_once_more(site, quick):
    site.pages[APPLY_PATH] = LATE_HANDLER
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "applied", result.reason
    assert site.applied == [{"job_id": 442770, "is_interested": True}]


async def test_a_button_that_never_sends_is_a_temporary_failure_not_submitted(site, quick):
    from jobapp.portals.instahyre.adapter import NOT_SENT
    from jobapp.reasons import failure_kind
    site.pages[APPLY_PATH] = DEAD_BUTTON
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "failed" and result.reason == NOT_SENT and site.applied == []
    assert failure_kind(result.reason, "instahyre") == "temporary"


async def test_a_sent_apply_without_an_answer_is_applied_when_the_page_says_applied(site, quick):
    site.pages[APPLY_PATH] = APPLY_PAGE
    site.apply_delay, site.after_apply = 3.0, {APPLY_PATH: APPLIED_PAGE}
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "applied", result.reason
    assert len(site.applied) == 1  # never clicked twice


async def test_a_sent_apply_without_an_answer_stays_unconfirmed_and_is_not_clicked_again(site, quick):
    from jobapp.portals.instahyre.adapter import SUBMIT_UNCONFIRMED
    site.pages[APPLY_PATH] = APPLY_PAGE
    site.apply_delay = 3.0
    result = await adapter(site).apply(job(), bank=None)
    assert result.outcome == "failed" and result.reason == SUBMIT_UNCONFIRMED
    assert len(site.applied) == 1


async def test_the_inbox_read_returns_new_recruiter_messages_only_once(site):
    from datetime import datetime, timezone

    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    a = adapter(site)
    [m] = await a.read_inbox(now, set())
    assert (m.message_id, m.sender, m.text, m.conv.company) == ("501", "Riya Recruiter", "Fill this\nopen", "Acme Games")
    assert m.links[0]["url"] == "https://www.instahyre.com/questionnaire/1/2"
    assert not a.inbox_due(now)  # next read in half an hour
    assert await a.read_inbox(now, {("111", m.conv.key)}) == []


async def test_a_signed_out_inbox_is_a_login_wall(site):
    from datetime import datetime, timezone

    site.api_status = 401
    with pytest.raises(PortalNeedsLogin):
        await adapter(site).read_inbox(datetime(2026, 12, 20, tzinfo=timezone.utc), set())
