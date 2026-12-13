import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from playwright.async_api import async_playwright

from jobapp.answers import AnswerBank
from jobapp.config import Settings
from jobapp.models import AnswerEntry, Job
from jobapp.portals.greenhouse.adapter import GreenhouseAdapter

FIX = Path(__file__).parents[2] / "fixtures/greenhouse"
FORM = (FIX / "embed_form.html").read_text()
QS = json.loads((FIX / "job_questions.json").read_text())
EMBED = "https://job-boards.greenhouse.io/embed/job_app?for=globex&token=8419107"
NOW = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
ANSWERS = {"First name": "Asha", "Last name": "Rao", "Phone number": "9000000000", "Country": "India",
           "Notice period": "30 days", "Current location": "Bengaluru", "LinkedIn URL": "https://linkedin.com/in/asha",
           "How many years of experience do you have?": "6 years or more", "Which tools do you use?": "Python, Spark",
           "Why do you want to join Globex?": "Data work", "Gender": "I prefer not to say"}


def bank(**over):
    rows = {**ANSWERS, **over}
    return AnswerBank([AnswerEntry(id=i, label=k, aliases=[k.lower()], kind="text", answer=v, sensitive=False)
                       for i, (k, v) in enumerate(rows.items(), start=1)])


@pytest.fixture
async def ctx():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome", headless=True, proxy={"server": "http://127.0.0.1:9"},
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"])
        c = await browser.new_context()

        async def route(r):
            if r.request.url.startswith("https://job-boards.greenhouse.io/embed/job_app"):
                await r.fulfill(status=200, content_type="text/html", body=FORM)
            else:
                await r.abort()

        await c.route("**/*", route)
        try:
            yield c
        finally:
            await c.close()
            await browser.close()


def job(**kw):
    return Job(id=7, portal="naukri", portal_job_id="n1", title="Senior Data Scientist", company="Globex", url="https://naukri.com/1",
               external_url="https://job-boards.greenhouse.io/globex/jobs/8419107", external_kind="greenhouse", **kw)


def adapter(ctx, tmp_path, *, mode="ok", questions=QS, status=200, code="Xq7Lm2Pa", codes=None):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 resume")
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(status, json=questions)

    async def open_page():
        p = await ctx.new_page()
        await p.add_init_script(f"window.__MODE = {json.dumps(mode)};")
        ad.last_page = p

        async def keep_open():  # the adapter closes its page; keep it to read what was submitted
            return None

        p.close = keep_open
        return p

    async def security_code(company, since, timeout_s):
        (codes if codes is not None else []).append((company, since))
        return code

    settings = Settings(owner_email="owner@example.com", resume_path=str(resume), data_dir=tmp_path)
    ad = GreenhouseAdapter(None, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), settings=settings,
                           now=lambda: NOW, open_apply_page=open_page, security_code=security_code)
    ad.seen = seen
    return ad


async def submitted(ad):
    return await ad.last_page.evaluate("window.__SUBMITTED")


async def test_fills_every_field_and_submits(ctx, tmp_path):
    ad = adapter(ctx, tmp_path)
    r = await ad.apply(job(), bank())
    assert r.outcome == "applied", r.reason
    assert ad.seen == ["https://boards-api.greenhouse.io/v1/boards/globex/jobs/8419107?questions=true"]
    s = await submitted(ad)
    assert s["first_name"] == "Asha" and s["resume"] == "resume.pdf"
    assert s["country"] == "India +91" and s["location"] == "Bengaluru, Karnataka, India"
    assert s["years"] == "6 years or more" and s["gender"] == "I prefer not to say"
    assert s["tools"] == ["question_104[]_11", "question_104[]_12"]
    assert set(r.used_entry_ids) >= {1, 2}


async def test_unknown_required_question_asks_before_opening_a_page(ctx, tmp_path):
    ad = adapter(ctx, tmp_path)
    opened = []
    ad._open_apply_page = lambda: opened.append(1)
    r = await ad.apply(job(), bank(**{"Why do you want to join Globex?": ""}))
    assert r.outcome == "needs_answer" and [q.text for q in r.questions] == ["Why do you want to join Globex?"]
    assert opened == []


async def test_security_code_from_gmail_is_typed(ctx, tmp_path):
    codes = []
    ad = adapter(ctx, tmp_path, mode="code", codes=codes)
    r = await ad.apply(job(), bank())
    assert r.outcome == "applied", r.reason
    assert await ad.last_page.evaluate("window.__CODE") == "Xq7Lm2Pa"
    assert codes and codes[0][0] == "Globex" and codes[0][1] == NOW


async def test_no_code_in_gmail_fails(ctx, tmp_path):
    r = await adapter(ctx, tmp_path, mode="code", code=None).apply(job(), bank())
    assert r.outcome == "failed" and "security code" in r.reason.lower()


async def test_field_errors_fail_with_the_errors(ctx, tmp_path):
    r = await adapter(ctx, tmp_path, mode="errors").apply(job(), bank())
    assert r.outcome == "failed" and "Enter a valid email" in r.reason and r.screenshot


async def test_a_challenge_stops_the_robot(ctx, tmp_path):
    r = await adapter(ctx, tmp_path, mode="captcha").apply(job(), bank())
    assert r.outcome == "failed" and r.reason.startswith("CAPTCHA on Globex")


async def test_a_removed_job_is_closed(ctx, tmp_path):
    r = await adapter(ctx, tmp_path, status=404, questions={"status": 404}).apply(job(), bank())
    assert r.outcome == "failed" and r.closed


async def test_a_required_cover_letter_goes_to_the_owner(ctx, tmp_path):
    qs = json.loads(json.dumps(QS))
    next(q for q in qs["questions"] if q["label"] == "Cover Letter")["required"] = True
    r = await adapter(ctx, tmp_path, questions=qs).apply(job(), bank())
    assert r.outcome == "failed" and r.reason.startswith("Cover letter required")
