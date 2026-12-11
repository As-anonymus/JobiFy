"""Browser tests for reading Naukri's Recommended Jobs tabs: a throwaway headless Chrome (the same
`context` fixture as test_apply_browser.py, behind a dead proxy) over a stand-in page. The page's own
script POSTs recom-jobs on load and on each tab click; the route answers from the scrubbed fixture.
Nothing here touches live Naukri."""
import copy
import json

import pytest

import jobapp.portals.naukri.adapter as adapter_mod
from jobapp.portals.base import PortalNeedsLogin
from jobapp.portals.naukri import selectors as S
from helpers import FIXTURES
from test_apply_browser import OneContext, client_redirect, context, open_pages  # noqa: F401  (context is a fixture)
from jobapp.portals.naukri.adapter import NaukriAdapter

pytestmark = pytest.mark.browser

LOGIN_URL = "https://www.naukri.com/nlogin/login"
SHARED_JOB = "081226050515"  # in both Applies and Handpicked
# A distinct jobId prefix per cluster, so each tab brings its own jobs.
PREFIX = {None: "10", "apply": "10", "RecoCID_recommended": "20", "profile": "30", "preference": "40",
          "similar_jobs": "50"}
PAGE_HTML = (FIXTURES / "naukri" / "reco_page.html").read_text()
BODY = json.loads((FIXTURES / "naukri" / "recom_jobs_profile.json").read_text())
NEO_BODY = json.loads((FIXTURES / "naukri" / "neo_agent_response.json").read_text())
NEO_API = "https://www.naukri.com/cloudgateway-mynaukri/jobseeker-agent-aggregator-services/v0/users/self/v2/agent-response"
# A stand-in Neo page: like the real one, it GETs the agent response as it loads. Clicks are logged.
NEO_HTML = ("<html><body><div class='chip'>Apply to all</div><script>"
            "document.addEventListener('click', e => (window.__clicks = window.__clicks || []).push('neo:' + e.target.textContent));"
            f"fetch('{NEO_API}', {{credentials: 'include'}});</script></body></html>")


def body_for(cluster) -> dict:
    data = copy.deepcopy(BODY)
    for job in data["jobDetails"]:
        old = job["jobId"]
        if old == SHARED_JOB and cluster in (None, "apply", "RecoCID_recommended"):
            continue
        job["jobId"] = PREFIX[cluster] + old[2:]
        job["jdURL"] = job["jdURL"].replace(old, job["jobId"])
    return data


class FakeReco:
    """Serves the stand-in page and recom-jobs; aborts every other request."""

    def __init__(self, page_html=PAGE_HTML, abort=(), garbage=(), neo="ok"):
        self.page_html = page_html
        self.neo = neo  # "ok" | "abort" | "login"
        self.neo_reads = 0
        self.abort = set(abort)
        self.garbage = set(garbage)
        self.clusters: list = []
        self.aborted: list[str] = []

    async def install(self, ctx):
        await ctx.route("**/*", self.handle)

    async def handle(self, route):
        url = route.request.url
        if url == S.NEO_URL:
            if self.neo == "login":
                await route.fulfill(content_type="text/html", body=client_redirect(LOGIN_URL))
            elif self.neo == "abort":
                await route.abort()
            else:
                await route.fulfill(content_type="text/html", body=NEO_HTML)
        elif S.NEO_MARKER in url:
            self.neo_reads += 1
            await route.fulfill(content_type="application/json", body=json.dumps(NEO_BODY))
        elif url == S.RECO_URL:
            await route.fulfill(content_type="text/html", body=self.page_html)
        elif url == LOGIN_URL:
            await route.fulfill(content_type="text/html", body="<html><body><form>Login</form></body></html>")
        elif S.RECO_MARKER in url and route.request.method == "POST":
            cluster = json.loads(route.request.post_data)["clusterId"]
            self.clusters.append(cluster)
            if cluster in self.abort:
                await route.abort()
            elif cluster in self.garbage:
                await route.fulfill(content_type="text/html", body="<html>not json</html>")
            else:
                await route.fulfill(content_type="application/json", body=json.dumps(body_for(cluster)))
        else:
            self.aborted.append(url)
            await route.abort()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(adapter_mod, "TIMEOUT_MS", 3_000)
    monkeypatch.setattr(adapter_mod, "RECO_TAB_PAUSE_S", (0, 0))


async def read(context, site, recorded=None):
    await site.install(context)
    a = NaukriAdapter(OneContext(context))
    if recorded is not None:
        # Keep the page's click log before the adapter closes the page.
        orig = a._close

        async def close(page):
            recorded.extend(await page.evaluate("window.__clicks || []"))
            await orig(page)

        a._close = close
    return await a.discover_recommended()


async def test_reads_all_five_tabs_with_sources(context):
    site = FakeReco()
    recorded: list[str] = []
    postings = await read(context, site, recorded)
    assert {p.found_via for p in postings} == {"reco_apply", "reco_handpicked", "reco_profile", "reco_preference",
                                               "reco_similar", "reco_neo"}
    # Only the four other tab headers were clicked, once each and in page order: never a job, Apply or Save.
    assert recorded == ["tab:Handpicked for you (74)", "tab:Profile (74)", "tab:Preferences (75)",
                        "tab:You might like (73)"]
    assert site.clusters == [None, "RecoCID_recommended", "profile", "preference", "similar_jobs"]
    assert len(postings) == len({p.portal_job_id for p in postings}) == 16  # 3 per tab, the shared job once, 2 from Neo
    assert all(p.portal == "naukri" and p.title and p.url.startswith("https://www.naukri.com/") for p in postings)
    assert site.aborted == [] and open_pages(context) == []


async def test_same_job_in_two_tabs_keeps_first_tab(context):
    postings = await read(context, FakeReco())
    assert [p.found_via for p in postings if p.portal_job_id == SHARED_JOB] == ["reco_apply"]


@pytest.mark.parametrize("how", ["abort", "garbage"])
async def test_missing_tab_response_skips_that_tab(context, how):
    site = FakeReco(abort=("profile",)) if how == "abort" else FakeReco(garbage=("profile",))
    postings = await read(context, site)
    sources = {p.found_via for p in postings}
    assert "reco_profile" not in sources and len(sources) == 5  # four tabs and Neo
    assert site.clusters[-2:] == ["preference", "similar_jobs"]  # the later tabs were still read
    assert open_pages(context) == []


async def test_missing_first_response_still_reads_other_tabs(context):
    site = FakeReco(abort=(None,))
    postings = await read(context, site)
    assert "reco_handpicked" in {p.found_via for p in postings}


async def test_reco_login_wall_raises_needs_login(context):
    site = FakeReco(page_html=client_redirect(LOGIN_URL))
    with pytest.raises(PortalNeedsLogin):
        await read(context, site)
    assert open_pages(context) == []


# After the first tab, clicking a tab shows a CAPTCHA over the page instead of loading the tab.
CAPTCHA_ON_CLICK = """<script>
document.querySelectorAll(".tab-list-item").forEach((tab) => tab.addEventListener("click", () => {
  document.body.insertAdjacentHTML("beforeend",
    '<div class="overlay"><img alt="captcha" width="120" height="40" style="display:block"></div>');
}));
</script></body>"""


async def test_challenge_after_first_tab_raises_needs_login(context):
    site = FakeReco(page_html=PAGE_HTML.replace("</body>", CAPTCHA_ON_CLICK), abort=("RecoCID_recommended",))
    with pytest.raises(PortalNeedsLogin):
        await read(context, site)
    assert site.clusters == [None, "RecoCID_recommended"]  # stopped: no further tab clicked
    assert open_pages(context) == []


async def test_page_without_tabs_and_no_response_is_an_error(context):
    from jobapp.portals.base import PortalError

    site = FakeReco(page_html="<html><body>Something else</body></html>")
    with pytest.raises(PortalError):
        await read(context, site)
    assert open_pages(context) == []


async def test_neo_picks_are_read_without_clicking_and_applied_ones_skipped(context):
    site = FakeReco()
    await site.install(context)
    a = NaukriAdapter(OneContext(context))
    neo = await a._read_neo(context)
    assert [(p.portal_job_id, p.found_via) for p in neo] == [("071025028622", "reco_neo"), ("101226014861", "reco_neo")]
    assert site.neo_reads == 1 and open_pages(context) == []


async def test_neo_is_read_at_most_twice_a_day(context):
    site = FakeReco()
    await site.install(context)
    a = NaukriAdapter(OneContext(context))
    await a.discover_recommended()
    second = await a.discover_recommended()
    assert site.neo_reads == 1 and "reco_neo" not in {p.found_via for p in second}


async def test_neo_failure_keeps_the_recommended_jobs(context):
    postings = await read(context, FakeReco(neo="abort"))
    assert "reco_neo" not in {p.found_via for p in postings} and len(postings) == 14
    assert open_pages(context) == []


async def test_neo_login_wall_needs_login(context):
    with pytest.raises(PortalNeedsLogin):
        await read(context, FakeReco(neo="login"))
