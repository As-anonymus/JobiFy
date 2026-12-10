import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobapp.matching import ProfileSpec
from jobapp.portals.base import JobDetail, JobPosting

FIXTURES = Path(__file__).parent / "fixtures"

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)
DETAIL = JobDetail(description="x")


def load(name: str) -> dict:
    return json.loads((FIXTURES / "naukri" / name).read_text())


def posting(id: str = "N0", **overrides) -> JobPosting:
    values = dict(
        portal="naukri",
        portal_job_id=id,
        title="Data Scientist",
        company="Acme Health",
        url=f"https://www.naukri.com/job/{id}",
        location_text="Hybrid - Pune",
        work_mode="hybrid",
        job_type=None,
        company_type=None,
        exp_min=3,
        exp_max=5,
        skills=("Python", "Machine Learning"),
        description="",
        posted_at=NOW - timedelta(days=1),
    )
    values.update(overrides)
    return JobPosting(**values)


def spec(**overrides) -> ProfileSpec:
    values = dict(
        id=1,
        name="DS",
        keywords=("Data Scientist", "Machine Learning", "GenAI", "LLM"),
        locations=("Pune", "Remote"),
        work_modes=("hybrid", "remote"),
    )
    values.update(overrides)
    return ProfileSpec(**values)


class _FakeContext:
    async def new_page(self):
        return object()


class FakeBrowser:
    async def context(self, portal: str):
        return _FakeContext()


def fake_capture(status, data, final_url):
    async def _capture(page, url, marker):
        return status, data, final_url

    return _capture


async def no_sleep(*a, **k):
    return None


class FakeAdapter:
    def __init__(self, postings=(), raises=None, name="naukri"):
        self.name = name
        self.postings = list(postings)
        self.raises = raises
        self.calls = 0

    async def discover(self, profile):
        self.calls += 1
        if self.raises is not None:
            raise self.raises
        return list(self.postings)

    async def fetch_details(self, posting):
        return DETAIL


class RecordingBrowser:
    def __init__(self):
        self.dropped = []

    async def drop(self, portal):
        self.dropped.append(portal)


class FakeApplyAdapter(FakeAdapter):
    """Applies with scripted results: each item is an ApplyResult or an exception to raise.

    `gate` (an asyncio.Event) holds every apply until set; `on_apply(job, bank)` runs at call time.
    """

    def __init__(self, results=(), name="naukri", gate=None, on_apply=None):
        super().__init__(name=name)
        self.results = list(results)
        self.gate = gate
        self.on_apply = on_apply
        self.applied: list[int] = []

    async def apply(self, job, bank, takeover=None):
        from jobapp.portals.base import ApplyResult

        self.takeover = takeover
        self.applied.append(job.id)
        if self.on_apply is not None:
            self.on_apply(job, bank)
        if self.gate is not None:
            await self.gate.wait()
        result = self.results.pop(0) if self.results else ApplyResult("applied")
        if isinstance(result, BaseException):
            raise result
        return result
