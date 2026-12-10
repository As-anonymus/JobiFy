"""Apify HTTP client, per-source budget and usage accounting.

The token is read through ``token_getter`` per request and sent only in the
Authorization header; it never appears in a URL, log line or exception message.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from . import config
from .models import ApifyUsage, AppSettings

API_BASE = "https://api.apify.com/v2"
RUN_TIMEOUT_SECONDS = 300.0
USAGE_TIMEOUT_SECONDS = 30.0
DEFAULT_CAP_USD = 4.50
BUDGET_REACHED = "Monthly Apify budget reached"


@dataclass(frozen=True)
class ActorSpec:
    actor: str
    usd_per_item: float
    sub_budget_usd: float
    max_items: int
    interval: timedelta

    @property
    def worst_case_usd(self) -> float:
        return self.max_items * self.usd_per_item


# Values come from the plan's Global Constraints; Task 6 (live check) confirms them.
ACTORS: dict[str, ActorSpec] = {
    "linkedin": ActorSpec("johnvc~linkedin-jobs-api", 0.00001, 0.50, 50, timedelta(hours=6)),
    "careers": ActorSpec("pk07007~ats-jobs-api", 0.001, 2.00, 40, timedelta(hours=24)),
    "linkedin_posts": ActorSpec("harvestapi~linkedin-post-search", 0.0015, 2.00, 20, timedelta(hours=24)),
}


class ApifyError(Exception):
    pass


class ApifyAuthError(ApifyError):
    pass


class ApifyCreditError(ApifyError):
    pass


class BudgetSkip(Exception):
    """A run was skipped; the message is the reason (not an error)."""


class ApifyClient:
    def __init__(self, http: httpx.AsyncClient, token_getter: Callable[[], str]):
        self._http = http
        self._token_getter = token_getter

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token_getter()}"}

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        status = response.status_code
        if status < 400:
            return
        if status in (401, 403):
            raise ApifyAuthError("Apify authorization failed")
        if status == 402:
            raise ApifyCreditError("Apify credit exhausted")
        raise ApifyError(f"Apify request failed (HTTP {status})")

    async def run_actor(self, actor: str, input: dict) -> list[dict]:
        response = await self._http.post(
            f"{API_BASE}/acts/{actor}/run-sync-get-dataset-items",
            json=input, headers=self._headers(), timeout=RUN_TIMEOUT_SECONDS,
        )
        self._raise_for(response)
        try:
            data = response.json()
        except ValueError:
            raise ApifyError("Unexpected Apify response") from None
        if not isinstance(data, list):
            raise ApifyError("Unexpected Apify response")
        return data

    async def monthly_usage_usd(self) -> float:
        response = await self._http.get(
            f"{API_BASE}/users/me/limits", headers=self._headers(), timeout=USAGE_TIMEOUT_SECONDS,
        )
        self._raise_for(response)
        try:
            return float(response.json()["data"]["current"]["monthlyUsageUsd"])
        except (KeyError, TypeError, ValueError):
            raise ApifyError("Unexpected Apify usage response") from None


def _month(now: datetime) -> str:
    return (now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)).strftime("%Y-%m")


def check_budget(session: Session, source: str, spec: ActorSpec, apify_usage_usd: float,
                 now: datetime) -> None:
    worst = spec.worst_case_usd
    row = session.get(ApifyUsage, (_month(now), source))
    spent = row.usd if row else 0.0
    if spent + worst > spec.sub_budget_usd + 1e-9:
        raise BudgetSkip(BUDGET_REACHED)
    settings = session.get(AppSettings, 1)
    cap = settings.apify_cap_usd if settings else DEFAULT_CAP_USD
    if apify_usage_usd + worst > cap + 1e-9:
        raise BudgetSkip(BUDGET_REACHED)


def record_usage(session: Session, source: str, items: int, spec: ActorSpec, now: datetime) -> None:
    key = (_month(now), source)
    row = session.get(ApifyUsage, key)
    if row is None:
        row = ApifyUsage(month=key[0], source=source, items=0, usd=0.0)
        session.add(row)
    row.items += items
    row.usd += items * spec.usd_per_item
    session.commit()


def has_token() -> bool:
    return config.has_secret("apify_token")


async def usage_or_skip(client: ApifyClient) -> float:
    """Monthly usage, or BudgetSkip when it can't be read (fail closed). Auth errors propagate."""
    try:
        return await client.monthly_usage_usd()
    except ApifyAuthError:
        raise
    except (ApifyError, httpx.HTTPError):
        raise BudgetSkip("Couldn't read Apify usage") from None
