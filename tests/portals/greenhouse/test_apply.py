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


def job(company_name_override=None, **kw):
    return Job(id=7, portal="naukri", portal_job_id="n1", title="Senior Data Scientist", company=company_name_override or "Globex",
               url="https://naukri.com/1",
               external_url="https://job-boards.greenhouse.io/globex/jobs/8419107", external_kind="greenhouse", **kw)


def adapter(ctx, tmp_path, *, mode="ok", questions=QS, status=200, code="Xq7Lm2Pa", codes=None, code_error=None):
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
        if code_error:
            raise code_error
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
    assert codes and isinstance(codes[0][0], tuple) and "Globex" in codes[0][0] and codes[0][1] == NOW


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


async def test_a_crash_after_submit_says_it_may_be_submitted(ctx, tmp_path):
    r = await adapter(ctx, tmp_path, mode="code", code_error=RuntimeError("gmail down")).apply(job(), bank())
    assert r.outcome == "failed" and r.reason.startswith("Submitted")


def test_the_robot_deadline_is_inside_the_queue_budget():
    from jobapp import apply_queue
    from jobapp.portals.greenhouse import adapter as gh

    assert gh.APPLY_DEADLINE_SECONDS < apply_queue.APPLY_TIMEOUT_SECONDS


async def test_take_over_pauses_the_robot_deadline(ctx, tmp_path):
    import contextlib

    class Takeover:
        reason = None

        def __init__(self):
            self.watched = []

        def watch(self, t):
            self.watched.append(t)

        def after_handover(self, fn):
            pass

        def submitting(self):
            return contextlib.nullcontext()

        async def hand_over(self, page):
            return "cancel"

    t = Takeover()
    r = await adapter(ctx, tmp_path, mode="captcha").apply(job(), bank(), takeover=t)
    assert r.reason.startswith("CAPTCHA on Globex") and t.watched


async def test_a_fill_problem_never_names_the_answer(ctx, tmp_path):
    r = await adapter(ctx, tmp_path).apply(job(), bank(Country="Atlantis-secret"))
    assert r.outcome == "failed" and "Country" in r.reason and "Atlantis-secret" not in r.reason


async def test_the_code_goes_into_the_code_box_not_another_field(ctx, tmp_path):
    ad = adapter(ctx, tmp_path, mode="code_single")
    r = await ad.apply(job(), bank())
    assert r.outcome == "applied", r.reason
    assert await ad.last_page.evaluate("window.__FIRST") == "Asha"


async def test_the_mail_lookup_uses_the_boards_name_too(ctx, tmp_path):
    codes = []
    await adapter(ctx, tmp_path, mode="code", codes=codes).apply(job(company_name_override="Globex India Pvt Ltd"), bank())
    assert isinstance(codes[0][0], tuple) and {"Globex", "Globex India Pvt Ltd"} <= set(codes[0][0])


@pytest.mark.parametrize("style, expected", [("position:absolute;top:-10000px;width:300px;height:500px", False),
                                             ("width:300px;height:500px", True), ("display:none", False)])
async def test_challenge_needs_a_visible_on_screen_frame(ctx, style, expected):
    from jobapp.portals.greenhouse.form import challenge

    p = await ctx.new_page()
    await p.set_content(f'<iframe src="https://www.google.com/recaptcha/enterprise/bframe?k=x" style="{style}"></iframe>')
    assert await challenge(p) is expected



async def test_resume_parsing_never_wipes_the_contact_fields(ctx, tmp_path):
    ad = adapter(ctx, tmp_path, mode="parse")
    r = await ad.apply(job(), bank())
    assert r.outcome == "applied", r.reason
    s = await submitted(ad)
    assert s["first_name"] == "Asha" and s["resume"] == "resume.pdf"


async def test_an_empty_dropdown_reads_as_empty_even_when_another_is_chosen(ctx, tmp_path):
    from jobapp.portals.greenhouse.form import _chosen
    from jobapp.portals.greenhouse.plan import Fill

    p = await ctx.new_page()
    await p.goto("https://job-boards.greenhouse.io/embed/job_app?for=globex&token=8419107")
    first = p.locator(".select__single-value").first
    await first.evaluate("e => e.textContent = 'Yes'")
    boxes = await p.locator("input[role=combobox]").evaluate_all("els => els.map(e => e.id)")
    assert await _chosen(p, Fill(boxes[0], "choice", "Yes", "q")) == "Yes"
    assert await _chosen(p, Fill(boxes[1], "choice", "No", "q")) == ""



async def test_a_resume_attached_before_the_form_is_ready_is_attached_again(ctx, tmp_path):
    ad = adapter(ctx, tmp_path, mode="late")
    r = await ad.apply(job(), bank())
    assert r.outcome == "applied", r.reason
    assert (await submitted(ad))["resume"] == "resume.pdf"


async def test_the_education_block_and_survey_consent_are_filled(ctx, tmp_path, monkeypatch):
    import sys
    sel = ('<div class="select" data-options=\'{o}\'><label for="{i}">{i}</label><div class="select__control">'
           '<div class="select__single-value"></div><input id="{i}" class="select__input" role="combobox" value=""/></div></div>')
    lists = {"schools": ["Indian Institute of Technology Delhi (IITD)"], "degrees": ["Bachelor's Degree", "Other"],
             "disciplines": ["Computer Science", "Other"]}
    extra = "".join(sel.format(i=i, o=json.dumps(o).replace("'", "&#39;")) for i, o in (
        ("school--0", lists["schools"]), ("degree--0", lists["degrees"]), ("discipline--0", lists["disciplines"]),
        ("end-month--0", ["May", "June"])))
    extra += ('<input id="start-year--0" type="number"/><input id="end-year--0" type="number"/>'
              '<input id="gdpr_demographic_data_consent_given_1" type="checkbox"/>')
    at = FORM.index('<div class="select" data-options=\'["Man"')
    monkeypatch.setattr(sys.modules[__name__], "FORM", FORM[:at] + extra + FORM[at:])
    qs = {**QS, "education": "education_required", "company_name": "Globex",
          "data_compliance": [{"demographic_data_consent_applies": True}]}
    ad = adapter(ctx, tmp_path, questions=qs)

    def handler(req):
        kind = req.url.path.rsplit("/", 1)[-1]
        ad.seen.append(req.url.path)
        return httpx.Response(200, json={"items": [{"text": t} for t in lists[kind]]} if kind in lists else qs)

    ad._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    r = await ad.apply(job(), bank(**{
        "School or University": "Indian Institute of Technology Delhi", "Degree": "Bachelor's Degree",
        "Field of study": "Computer Science", "Education \u2014 From": "2012", "Education \u2014 End year": "2016",
        "Education \u2014 End month": "May",
        "Globex \u2014 I consent to Globex collecting, storing, and processing my responses to the demographic data surveys": "Yes"}))
    assert r.outcome == "applied", (r.reason, r.questions)


async def test_unreadable_education_lists_fail_before_a_page_opens(ctx, tmp_path):
    ad = adapter(ctx, tmp_path, questions={**QS, "education": "education_required"})  # no "items" in the reply
    ad._open_apply_page = None
    r = await ad.apply(job(), bank())
    assert r.outcome == "failed" and "school and degree lists" in r.reason
