import httpx

from jobapp.links import lnkd_target, needs_resolving, resolve

LNKD_PAGE = ('<html><a href="https://www.linkedin.com/legal">Legal</a>'
             '<a class="artdeco-button" data-tracking-control-name="external_url_click" '
             'data-tracking-will-navigate href="https://jobs.acme.com/apply?id=1&amp;src=li">Continue</a></html>')


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_needs_resolving_only_short_and_tracking_links():
    assert needs_resolving("https://lnkd.in/g5XaQ54T")
    assert needs_resolving("https://ad.doubleclick.net/ddm/trackclk/x")
    assert not needs_resolving("https://jobs.acme.com/apply")
    assert not needs_resolving("https://in.linkedin.com/jobs/view/1")
    assert not needs_resolving("https://evil-lnkd.in/x") and not needs_resolving(None)


def test_lnkd_target_reads_the_continue_link_only():
    assert lnkd_target(LNKD_PAGE) == "https://jobs.acme.com/apply?id=1&src=li"
    assert lnkd_target('<a href="https://jobs.acme.com">x</a>') is None  # not the marked link
    assert lnkd_target(LNKD_PAGE.replace("https://jobs.acme.com", "https://www.linkedin.com")) is None
    assert lnkd_target(LNKD_PAGE.replace("https://jobs.acme.com", "javascript:alert(1)//")) is None


async def test_resolve_lnkd_in_and_tracker_redirects():
    def handler(request):
        if request.url.host == "lnkd.in":
            return httpx.Response(200, text=LNKD_PAGE)
        if request.url.host == "ad.doubleclick.net":
            return httpx.Response(302, headers={"location": "https://jobs.citi.com/job/1"})
        return httpx.Response(200, text="job page")

    async with client(handler) as http:
        assert await resolve("https://lnkd.in/abc", http) == "https://jobs.acme.com/apply?id=1&src=li"
        assert await resolve("https://ad.doubleclick.net/ddm/trackclk/x", http) == "https://jobs.citi.com/job/1"
        assert await resolve("https://jobs.acme.com/apply", http) is None  # nothing to resolve


async def test_resolve_failures_keep_the_original_link():
    def handler(request):
        if request.url.host == "lnkd.in":
            return httpx.Response(200, text="<html>no target</html>")
        raise httpx.ConnectError("down", request=request)

    async with client(handler) as http:
        assert await resolve("https://lnkd.in/abc", http) is None
        assert await resolve("https://ad.doubleclick.net/x", http) is None
