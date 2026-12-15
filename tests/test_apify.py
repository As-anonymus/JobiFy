from datetime import datetime, timezone

import httpx
import pytest

from jobapp import apify
from jobapp.apify import (
    ACTORS, ApifyAuthError, ApifyClient, ApifyCreditError, ApifyError, BudgetSkip,
    check_budget, record_usage, usage_or_skip,
)
from jobapp.models import ApifyUsage

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def client_for(handler) -> ApifyClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ApifyClient(http, lambda: "tok")


def run_api(items, statuses=("RUNNING", "SUCCEEDED"), seen=None):
    """A fake Apify API: start → status polls (one per entry after the first) → dataset items."""
    states = list(statuses)

    def handler(request):
        if seen is not None:
            seen.append(request)
        path = request.url.path
        if request.method == "POST" and path.endswith("/runs"):
            return httpx.Response(201, json={"data": {"id": "r1", "defaultDatasetId": "d1", "status": states.pop(0)}})
        if path == "/v2/actor-runs/r1":
            return httpx.Response(200, json={"data": {"id": "r1", "defaultDatasetId": "d1", "status": states.pop(0)}})
        if path == "/v2/actor-runs/r1/abort":
            return httpx.Response(200, json={"data": {"id": "r1", "status": "ABORTING"}})
        if path == "/v2/datasets/d1/items":
            return items if isinstance(items, httpx.Response) else httpx.Response(200, json=items)
        return httpx.Response(404)

    return handler


async def test_run_actor_starts_a_run_waits_for_it_and_reads_its_dataset():
    seen = []
    payload = {"keyword": "x", "maxJobs": 5}
    items = await client_for(run_api([{"a": 1}], ("READY", "RUNNING", "SUCCEEDED"), seen)).run_actor(
        "johnvc~linkedin-jobs-api", payload)
    assert items == [{"a": 1}]
    start = seen[0]
    assert (start.method, start.url.path) == ("POST", "/v2/acts/johnvc~linkedin-jobs-api/runs")
    import json
    assert json.loads(start.content) == payload
    polls = [r for r in seen if r.url.path == "/v2/actor-runs/r1"]
    assert len(polls) == 2 and all(r.url.params["waitForFinish"] == "60" for r in polls)
    assert seen[-1].url.path == "/v2/datasets/d1/items"
    for r in seen:
        assert r.headers["Authorization"] == "Bearer tok" and "tok" not in str(r.url)


async def test_run_actor_failed_run_raises():
    with pytest.raises(ApifyError, match="FAILED"):
        await client_for(run_api([], ("RUNNING", "FAILED"))).run_actor("a~b", {})


async def test_run_actor_aborts_a_run_past_the_limit(monkeypatch):
    seen = []
    monkeypatch.setattr(apify, "RUN_MAX_SECONDS", -1)
    with pytest.raises(ApifyError, match="too long"):
        await client_for(run_api([], ("RUNNING",) * 3, seen)).run_actor("a~b", {})
    assert seen[-1].url.path == "/v2/actor-runs/r1/abort"


@pytest.mark.parametrize("status,exc", [
    (401, ApifyAuthError), (403, ApifyAuthError), (402, ApifyCreditError), (500, ApifyError),
])
async def test_run_actor_maps_errors(status, exc):
    client = client_for(lambda r: httpx.Response(status, text="bad tok"))
    with pytest.raises(exc) as info:
        await client.run_actor("a~b", {})
    assert type(info.value) is exc
    assert "tok" not in str(info.value)


async def test_monthly_usage_reads_current_usage():
    client = client_for(lambda r: httpx.Response(
        200, json={"data": {"current": {"monthlyUsageUsd": 1.23}, "limits": {"maxMonthlyUsageUsd": 5}}}))
    assert await client.monthly_usage_usd() == 1.23


def test_budget_skips_when_sub_budget_exceeded(session):
    session.add(ApifyUsage(month="2026-12", source="careers", items=1990, usd=1.99))
    session.commit()
    with pytest.raises(BudgetSkip, match="Monthly Apify budget reached"):
        check_budget(session, "careers", ACTORS["careers"], 0.0, NOW)


def test_budget_skips_when_overall_cap_exceeded(session):
    from jobapp.models import ensure_defaults
    ensure_defaults(session)
    with pytest.raises(BudgetSkip, match="Monthly Apify budget reached"):
        check_budget(session, "careers", ACTORS["careers"], 4.49, NOW)


def test_budget_allows_within_limits(session):
    from jobapp.models import ensure_defaults
    ensure_defaults(session)
    session.add(ApifyUsage(month="2026-11", source="careers", items=2000, usd=2.0))  # other month
    session.commit()
    check_budget(session, "careers", ACTORS["careers"], 1.0, NOW)


async def test_budget_fails_closed_when_usage_unreadable():
    with pytest.raises(BudgetSkip, match="Couldn't read Apify usage"):
        await usage_or_skip(client_for(lambda r: httpx.Response(500)))

    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(BudgetSkip, match="Couldn't read Apify usage"):
        await usage_or_skip(client_for(boom))
    with pytest.raises(ApifyAuthError):
        await usage_or_skip(client_for(lambda r: httpx.Response(401)))
    ok = client_for(lambda r: httpx.Response(200, json={"data": {"current": {"monthlyUsageUsd": 2}}}))
    assert await usage_or_skip(ok) == 2


def test_record_usage_accumulates_per_month_and_source(session):
    spec = ACTORS["careers"]
    record_usage(session, "careers", 10, spec, NOW)
    record_usage(session, "careers", 5, spec, NOW)
    row = session.get(ApifyUsage, ("2026-12", "careers"))
    assert row.items == 15
    assert row.usd == pytest.approx(15 * spec.usd_per_item)
    record_usage(session, "careers", 3, spec, datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert session.get(ApifyUsage, ("2027-01", "careers")).items == 3
    assert session.get(ApifyUsage, ("2026-12", "careers")).items == 15


def test_has_token_wraps_has_secret(monkeypatch):
    monkeypatch.setattr(apify.config, "has_secret", lambda name: name == "apify_token")
    assert apify.has_token() is True


def test_source_portals_seeded(session):
    from jobapp.models import SOURCE_PORTALS, PortalState, ensure_defaults
    ensure_defaults(session)
    for p in SOURCE_PORTALS:
        assert session.get(PortalState, p) is not None
    assert set(ACTORS) == set(SOURCE_PORTALS)


def test_actor_specs_match_constraints():
    from datetime import timedelta
    got = {k: (v.usd_per_item, v.sub_budget_usd, v.max_items, v.interval) for k, v in ACTORS.items()}
    assert got == {
        "linkedin": (0.00001, 0.50, 50, timedelta(hours=6)),
        "careers": (0.001, 2.00, 40, timedelta(hours=24)),
        "linkedin_posts": (0.0015, 2.00, 20, timedelta(hours=24)),
        "indeed": (0.0001, 0.50, 50, timedelta(hours=8)),
    }


async def test_usage_or_skip_fails_closed_on_connect_error():
    def boom(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(BudgetSkip, match="Couldn't read Apify usage"):
        await usage_or_skip(client_for(boom))


@pytest.mark.parametrize("response", [
    httpx.Response(200, text="<html>not json"), httpx.Response(200, json={"a": 1}),
])
async def test_run_actor_rejects_non_list_dataset(response):
    with pytest.raises(ApifyError):
        await client_for(run_api(response, ("SUCCEEDED",))).run_actor("a~b", {})


async def test_run_actor_rejects_unexpected_start_response():
    with pytest.raises(ApifyError):
        await client_for(lambda r: httpx.Response(201, text="<html>")).run_actor("a~b", {})


def test_month_treats_naive_as_utc(session):
    record_usage(session, "careers", 1, ACTORS["careers"], datetime(2026, 12, 31, 23, 0))
    assert session.get(ApifyUsage, ("2026-12", "careers")) is not None


def flaky(handler, fail_paths, times):
    """Times out the first `times` requests to each path in `fail_paths`, then answers."""
    left = {p: times for p in fail_paths}

    def wrapped(request):
        p = request.url.path
        if left.get(p, 0) > 0:
            left[p] -= 1
            raise httpx.ReadTimeout("timed out", request=request)
        return handler(request)
    return wrapped


async def test_run_actor_asks_again_when_a_status_check_or_dataset_read_times_out(monkeypatch):
    monkeypatch.setattr(apify, "RETRY_PAUSE_SECONDS", 0)
    seen = []
    api = flaky(run_api([{"a": 1}], seen=seen), ("/v2/actor-runs/r1", "/v2/datasets/d1/items"), 2)
    assert await client_for(api).run_actor("a~b", {}) == [{"a": 1}]
    assert [r.method for r in seen if r.url.path == "/v2/acts/a~b/runs"] == ["POST"]  # one paid run


async def test_run_actor_gives_up_after_repeated_timeouts(monkeypatch):
    monkeypatch.setattr(apify, "RETRY_PAUSE_SECONDS", 0)
    api = flaky(run_api([]), ("/v2/actor-runs/r1",), apify.NETWORK_RETRIES + 1)
    with pytest.raises(httpx.ReadTimeout):
        await client_for(api).run_actor("a~b", {})
