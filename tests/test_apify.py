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


async def test_run_actor_posts_input_with_bearer_header():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=[{"a": 1}])

    payload = {"keyword": "x", "maxJobs": 5}
    items = await client_for(handler).run_actor("johnvc~linkedin-jobs-api", payload)
    req = seen[0]
    assert items == [{"a": 1}]
    assert req.method == "POST"
    assert req.url.path == "/v2/acts/johnvc~linkedin-jobs-api/run-sync-get-dataset-items"
    assert req.headers["Authorization"] == "Bearer tok"
    assert "tok" not in str(req.url)
    import json
    assert json.loads(req.content) == payload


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
    }


async def test_usage_or_skip_fails_closed_on_connect_error():
    def boom(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(BudgetSkip, match="Couldn't read Apify usage"):
        await usage_or_skip(client_for(boom))


@pytest.mark.parametrize("response", [
    httpx.Response(200, text="<html>not json"), httpx.Response(200, json={"a": 1}),
])
async def test_run_actor_rejects_non_list_json(response):
    with pytest.raises(ApifyError):
        await client_for(lambda r: response).run_actor("a~b", {})


def test_month_treats_naive_as_utc(session):
    record_usage(session, "careers", 1, ACTORS["careers"], datetime(2026, 12, 31, 23, 0))
    assert session.get(ApifyUsage, ("2026-12", "careers")) is not None
