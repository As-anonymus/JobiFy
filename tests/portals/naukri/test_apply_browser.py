"""Browser tests for Naukri apply: a throwaway headless Chrome over the scrubbed fixtures.

Every request is answered by `context.route` from local fixtures; anything else is aborted, so
these tests never reach live Naukri. The persistent profile in data/browser/naukri is not used.
"""
import json
from types import SimpleNamespace

import pytest
from playwright.async_api import async_playwright

from jobapp.answers import AnswerBank, Question
from jobapp.models import AnswerEntry
from jobapp.portals.base import PortalNeedsLogin
from jobapp.portals.naukri import selectors as S
from jobapp.portals.naukri.adapter import NaukriAdapter
from jobapp.portals.naukri.chatbot import ApplyTraffic, PlaywrightChatbotPage
from helpers import FIXTURES, no_sleep

pytestmark = pytest.mark.browser

APPLY_DIR = FIXTURES / "naukri" / "apply"
CHATBOT_JOB_ID = "021226023317"
INSTANT_JOB_ID = "041226011455"
JOB_URL = "https://www.naukri.com/job-listings-data-scientist-{}"
CONFIRM_URL = "https://www.naukri.com/myapply/saveApply?strJobsarr=[{}]"

PY = Question("How many years of experience do you have in Python?")
SQL = Question("How many years of experience do you have in SQL?")
AWS = Question("How many years of experience do you have in AWS ?")


def fixture(name: str) -> str:
    return (APPLY_DIR / name).read_text()


def fixture_body(name: str) -> dict:
    return json.loads(fixture(name))["body"]


@pytest.fixture
async def context():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            # Same as jobapp/browser.py: this Mac's MDM kills Chrome when extensions are disabled.
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"],
        )
        ctx = await browser.new_context()
        try:
            yield ctx
        finally:
            await ctx.close()
            await browser.close()


@pytest.fixture
async def page(context):
    p = await context.new_page()
    yield p
    await p.close()


class OneContext:
    """Stands in for BrowserManager: hands out the throwaway context."""

    def __init__(self, ctx):
        self.ctx = ctx

    async def context(self, portal):
        return self.ctx


# Minimal stand-in for Naukri's page script: clicking Apply POSTs to the apply endpoint; a chatbot
# reply shows the recorded drawer (fixture 1, loader and all), Save POSTs each answer to the respond
# endpoint, and a committed reply navigates to the confirmation page like the real CLOSE action.
SIMULATOR_JS = """
const APPLY = '/cloudgateway-workflow/workflow-services/apply-workflow/v1/apply';
const RESPOND = '/cloudgateway-chatbot/chatbot-services/botapi/v5/respond';
const btn = document.getElementById('apply-button');
function botLine(text) {
  const li = document.createElement('li');
  li.className = 'botItem chatbot_ListItem';
  li.innerHTML = '<div class="botMsg msg "><div><span></span></div></div>';
  li.querySelector('span').textContent = text;
  document.querySelector('ul.list').appendChild(li);
}
function userLine(text) {
  const li = document.createElement('li');
  li.className = 'userItem chatbot_ListItem';
  li.innerHTML = '<div class="userMsg msg "><div class="chatbot_msgWrapper"><span></span></div></div>';
  li.querySelector('span').textContent = text;
  document.querySelector('ul.list').appendChild(li);
}
function showTurn(turn) {
  document.querySelectorAll('li.loader').forEach(l => l.remove());
  const lines = turn.speechResponse.map(s => s.response);
  const list = document.querySelector('ul.list');
  // The first turn's greeting is already in the recorded drawer.
  (list.querySelectorAll('li.botItem').length ? lines.slice(-1) : lines).forEach(botLine);
  if (turn.dataCommitted) {
    document.querySelector('.chatbot_SendMessageContainer').classList.add('d-none');
    setTimeout(() => { location.href = window.CONFIRM_URL; }, 200);
  }
}
const input = () => document.querySelector('div.textArea[contenteditable="true"]');
const send = () => document.querySelector('div.send');
document.addEventListener('input', () => {
  send().classList.toggle('disabled', !input().textContent.trim());
});
document.addEventListener('click', async (e) => {
  if (!e.target.closest('div.send') || send().classList.contains('disabled')) return;
  const text = input().textContent.trim();
  input().textContent = '';
  send().classList.add('disabled');
  userLine(text);
  const r = await fetch(RESPOND, {method: 'POST', body: JSON.stringify({input: {text: [text], id: ['-1']}})});
  setTimeout(async () => showTurn(await r.json()), 150);
});
btn.addEventListener('click', async () => {
  const r = await fetch(APPLY, {method: 'POST', body: '{}'});
  const body = await r.json();
  if (body.chatbotResponse) {
    document.body.insertAdjacentHTML('beforeend', document.getElementById('drawer').innerHTML);
    setTimeout(() => showTurn(body.chatbotResponse), 150);
  } else if (body.applyStatus) {
    location.href = window.CONFIRM_URL;
  }
});
"""


def job_page(header: str, job_id: str, extra: str = "") -> str:
    return (
        f"<html><head><title>Data Scientist</title></head><body>{header}{extra}"
        f"<template id='drawer'>{fixture('chatbot_drawer_1_loading.html')}</template>"
        f"<script>window.CONFIRM_URL = {json.dumps(CONFIRM_URL.format(job_id))};{SIMULATOR_JS}</script>"
        "</body></html>"
    )


class FakeNaukri:
    """Serves one job page and the recorded apply/respond JSON; aborts every other request."""

    def __init__(self, job_id, header=None, apply_body=None, responds=(), extra=""):
        self.job_id = job_id
        self.page_html = job_page(header or fixture("job_header_apply_button.html"), job_id, extra)
        self.apply_body = apply_body
        self.responds = list(responds)
        self.sent_answers: list[str] = []
        self.apply_posts = 0
        self.aborted: list[str] = []

    async def install(self, ctx):
        await ctx.route("**/*", self.handle)

    async def handle(self, route):
        url = route.request.url
        if url == JOB_URL.format(self.job_id):
            await route.fulfill(content_type="text/html", body=self.page_html)
        elif S.APPLY_ENDPOINT in url and self.apply_body is not None:
            self.apply_posts += 1
            await route.fulfill(content_type="application/json", body=json.dumps(self.apply_body))
        elif S.RESPOND_ENDPOINT in url and self.responds:
            self.sent_answers.append(json.loads(route.request.post_data)["input"]["text"][0])
            await route.fulfill(content_type="application/json", body=json.dumps(self.responds.pop(0)))
        elif "/myapply/saveApply" in url:
            html = f"<html><head><title>Apply Confirmation</title></head><body>{fixture('applied_confirmation_chatbot.html')}</body></html>"
            await route.fulfill(content_type="text/html", body=html)
        else:
            self.aborted.append(url)
            await route.abort()


def job(job_id):
    return SimpleNamespace(url=JOB_URL.format(job_id), portal_job_id=job_id, title="Data Scientist")


def number_entry(id, alias, answer):
    return AnswerEntry(id=id, label=f"{alias} experience", answer=answer, aliases=[alias], kind="number")


def adapter(ctx):
    return NaukriAdapter(OneContext(ctx), apply_delay=no_sleep)


def open_pages(ctx):
    return [p for p in ctx.pages if not p.is_closed()]


# --- chatbot page over the drawer fixtures ---

async def test_reads_question_kind_and_options_from_fixture(page):
    # JSON first: the latest bot turn names the question, its input kind and options.
    await page.set_content(fixture("chatbot_drawer_3_q2.html"))
    traffic = ApplyTraffic(CHATBOT_JOB_ID)
    traffic.record("apply", 200, fixture_body("apply_chatbot.json"))
    traffic.record("respond", 200, fixture_body("respond_q2.json"))
    q = await PlaywrightChatbotPage(page, traffic).current_question()
    assert q == SQL and q.kind == "text" and q.options == ()

    # DOM second: without JSON the last bot line after the last answer is the question.
    await page.set_content(fixture("chatbot_drawer_4_q3.html"))
    assert await PlaywrightChatbotPage(page).current_question() == AWS


async def test_loading_and_done_drawers_have_no_question(page):
    cb = PlaywrightChatbotPage(page, turn_timeout_ms=300)
    await page.set_content(fixture("chatbot_drawer_5_done.html"))
    assert await cb.current_question() is None
    await page.set_content(fixture("chatbot_drawer_1_loading.html"))
    with pytest.raises(Exception, match="No reply"):
        await cb.current_question()


async def test_success_marker_detected(page):
    cb = PlaywrightChatbotPage(page, confirm_timeout_ms=300)
    await page.set_content(fixture("chatbot_drawer_4_q3.html"))
    assert await cb.outcome() == "pending"
    for name in ("applied_confirmation_chatbot.html", "applied_confirmation_instant.html"):
        await page.set_content(fixture(name))
        assert await cb.outcome() == "applied"
    # JSON: the committed final respond is success even before the page navigates.
    await page.set_content(fixture("chatbot_drawer_5_done.html"))
    traffic = ApplyTraffic(CHATBOT_JOB_ID)
    traffic.record("respond", 200, fixture_body("respond_done.json"))
    assert await PlaywrightChatbotPage(page, traffic, confirm_timeout_ms=300).outcome() == "applied"


async def test_choice_option_clicked_by_label(page):
    # SYNTHETIC: choice inputs were never observed; options are chips in the drawer footer here.
    await page.set_content(fixture("chatbot_drawer_4_q3.html").replace(
        '<div id="_sj0n53812Footer" class="footerWrapper">',
        '<div class="chipsContainer"><div class="chatbot_Chip" onclick="window.picked=this.textContent">Yes</div>'
        '<div class="chatbot_Chip" onclick="window.picked=this.textContent">No</div></div>'
        '<div id="_sj0n53812Footer" class="footerWrapper">'))
    cb = PlaywrightChatbotPage(page, turn_timeout_ms=300)
    q = Question("How many years of experience do you have in AWS ?", "choice", ("Yes", "No"))
    await cb.answer(q, "No")
    assert await page.evaluate("window.picked") == "No"
    with pytest.raises(Exception, match="unsupported input"):
        await cb.answer(Question(q.text, "choice", ("Maybe",)), "Maybe")


# --- NaukriAdapter.apply end to end against the simulator ---

async def test_instant_apply(context):
    site = FakeNaukri(INSTANT_JOB_ID, apply_body=fixture_body("apply_instant.json"))
    await site.install(context)
    r = await adapter(context).apply(job(INSTANT_JOB_ID), AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 1
    assert open_pages(context) == []


async def test_chatbot_known_answers_applied(context):
    site = FakeNaukri(CHATBOT_JOB_ID, apply_body=fixture_body("apply_chatbot.json"),
                      responds=[fixture_body(n) for n in ("respond_q2.json", "respond_q3.json", "respond_done.json")])
    await site.install(context)
    bank = AnswerBank([number_entry(1, "python", "5"), number_entry(2, "sql", "4"), number_entry(3, "aws", "2")])
    r = await adapter(context).apply(job(CHATBOT_JOB_ID), bank)
    assert r.outcome == "applied", r.reason
    assert site.sent_answers == ["5", "4", "2"]
    assert r.used_entry_ids == (1, 2, 3)
    assert open_pages(context) == []


async def test_chatbot_unknown_question_returns_all_unanswered_without_typing(context):
    site = FakeNaukri(CHATBOT_JOB_ID, apply_body=fixture_body("apply_chatbot.json"),
                      responds=[fixture_body(n) for n in ("respond_q2.json", "respond_q3.json", "respond_done.json")])
    await site.install(context)
    r = await adapter(context).apply(job(CHATBOT_JOB_ID), AnswerBank([number_entry(1, "python", "5")]))
    assert r.outcome == "needs_answer"
    assert r.questions == (SQL, AWS)
    assert site.sent_answers == ["5"]  # nothing sent for SQL
    assert open_pages(context) == []


async def test_already_applied_returns_applied(context):
    # SYNTHETIC fixture (already-applied state not observed live); see the file's comment.
    site = FakeNaukri(CHATBOT_JOB_ID, header=fixture("job_header_already_applied_synthetic.html"),
                      apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "applied" and site.apply_posts == 0
    assert open_pages(context) == []


async def test_company_site_detected(context):
    # SYNTHETIC fixture (company-site state not observed live); see the file's comment.
    site = FakeNaukri(CHATBOT_JOB_ID, header=fixture("job_header_company_site_synthetic.html"),
                      apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Redirects to company site"
    assert site.apply_posts == 0 and r.screenshot
    assert open_pages(context) == []


async def test_other_button_text_fails_without_clicking(context):
    header = fixture("job_header_apply_button.html").replace(">Apply</button>", ">Apply now</button>")
    site = FakeNaukri(CHATBOT_JOB_ID, header=header, apply_body=fixture_body("apply_chatbot.json"))
    await site.install(context)
    r = await adapter(context).apply(job(CHATBOT_JOB_ID), AnswerBank([]))
    assert r.outcome == "failed" and r.reason == "Apply button says 'Apply now'"
    assert site.apply_posts == 0 and r.screenshot


@pytest.mark.parametrize("extra", [
    '<iframe src="https://www.google.com/recaptcha/api2/anchor" title="reCAPTCHA"></iframe>',
    '<input type="text" name="otp" placeholder="Enter OTP">',
])
async def test_captcha_or_otp_raises_needs_login(context, extra):
    site = FakeNaukri(CHATBOT_JOB_ID, apply_body=fixture_body("apply_chatbot.json"), extra=extra)
    await site.install(context)
    with pytest.raises(PortalNeedsLogin):
        await adapter(context).apply(job(CHATBOT_JOB_ID), AnswerBank([]))
    assert site.apply_posts == 0
    assert open_pages(context) == []


async def test_login_redirect_raises_needs_login(context):
    async def handle(route):
        if "/nlogin/login" in route.request.url:
            await route.fulfill(content_type="text/html", body="<html><body>Login</body></html>")
        elif route.request.url == JOB_URL.format(CHATBOT_JOB_ID):
            await route.fulfill(status=302, headers={"location": "https://www.naukri.com/nlogin/login"})
        else:
            await route.abort()

    await context.route("**/*", handle)
    with pytest.raises(PortalNeedsLogin):
        await adapter(context).apply(job(CHATBOT_JOB_ID), AnswerBank([]))
    assert open_pages(context) == []
