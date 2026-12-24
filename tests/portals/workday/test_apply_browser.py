"""Browser tests for WorkdayAdapter.apply: a throwaway headless Chrome over the scrubbed fixtures.

Every request is answered by `context.route` from tests/fixtures/workday/apply; anything else is
aborted, and Chrome also runs behind the dead proxy 127.0.0.1:9 (with the R27 flags), so nothing
reaches a live Workday site. The persistent profile in data/browser/workday is not used.

The fixtures have no scripts, so each served page gets a small stand-in for Workday's own:
- job page (01): the "Start Your Application" popup is taken out and shown again when Apply is clicked;
- Create Account (02): the click filter posts what the form holds to a test endpoint, then goes on;
- Autofill with Resume (03): choosing a file posts its bytes to a test endpoint, then shows 04;
- Continue / Submit move to the next fixture (Submit first posts to .../finalize, like Workday);
- the sign-in chooser (14, Haleon): "Sign in with email" opens the email form (15); a social button
  only reports that it was clicked (it must never be).
Form steps (05) also get the step engine's widget stand-in from test_form_browser.py.
"""
import json
import logging

import pytest
from playwright.async_api import async_playwright

from jobapp.answers import AnswerBank
from jobapp.models import AnswerEntry
from jobapp.portals.workday import accounts
from jobapp.portals.workday.adapter import WorkdayAdapter
from jobapp.portals.workday.apply_page import PlaywrightApplyPage
from jobapp.portals.workday.form import FieldView, StepView, consent_text
from helpers import FIXTURES, no_sleep
from workday.test_form_browser import HEAR, NAMES, OPTIONS, PROMPTS, SHIM_JS
from jobapp.portals.workday import adapter as adapter_mod

pytestmark = pytest.mark.browser

APPLY_DIR = FIXTURES / "workday" / "apply"
HOST = "https://expedia.wd108.myworkdayjobs.com"
JOB_URL = f"{HOST}/en-US/search/job/India---Bangalore/Data-Scientist-III---Loyalty-Analytics_R-111579-1"
COMPANY = "Expedia Group"
PASSWORD = "Bq4!browser-Pw#7x"
RESUME_NAME = "resume.pdf"

PAGES = {
    "/flow/autofill": "03_autofill_resume_empty.html",
    "/flow/autofill-done": "04_autofill_resume_uploaded.html",
    "/flow/myinfo": "05_my_information.html",
    "/flow/review": "12_review.html",
    "/flow/home": "13_success_candidate_home.html",
}

# Round 4 (live Haleon): the step container renders first and its formField wrappers later (or never).
DEFER_JS = """
(() => {
  const ms = window.__DEFER_FIELDS;
  if (ms === null) return;
  const root = document.querySelector('[data-automation-id="applyFlowMyInfoPage"]');
  const parked = [...root.querySelectorAll('[data-automation-id^="formField-"]')]
    .filter(w => !w.parentElement.closest('[data-automation-id^="formField-"]'));
  const spots = parked.map(w => [w.parentElement, w.nextSibling]);
  parked.forEach(w => w.remove());
  if (ms < 0) return;
  setTimeout(() => {
    for (let i = parked.length - 1; i >= 0; i--) spots[i][0].insertBefore(parked[i], spots[i][1]);
    document.getElementById('name--legalName--firstName').value = 'JANE';  // autofill's capitals
  }, ms);
})();
"""

# Round 10 (live Haleon): a Resume/CV item still uploading on My Information (the name shows at once; the
# loading dots and the "<name> loading" live message go when the upload finishes). ms < 0: never finishes.
UPLOADING_JS = """
(() => {
  const ms = window.__UPLOADING_MS;
  if (ms === null) return;
  const root = document.querySelector('[data-automation-id="applyFlowMyInfoPage"]');
  const group = document.createElement('div');
  group.innerHTML = '<div role="group" aria-labelledby="Resume/CV-section"><h4 id="Resume/CV-section">Resume/CV</h4>'
    + '<div data-automation-id="formField-" data-fkit-id="resumeAttachments--attachments"><label>Upload a file'
    + ' (5MB max)<abbr aria-hidden="true">*</abbr></label><div data-automation-id="attachments-FileUpload">'
    + '<button type="button" data-automation-id="select-files" id="resumeAttachments--attachments">Select files</button>'
    + '<input data-automation-id="file-upload-input-ref" type="file" multiple=""><div data-automation-id="file-upload-item">'
    + '<div data-automation-id="ariaLive"><div data-automation-id="ariaLiveMessage" role="alert">' + window.__RESUME_NAME
    + ' loading</div></div><div data-automation-id="file-upload-item-name">' + window.__RESUME_NAME + '</div>'
    + '<div>52.2 KB</div><div data-automation-id="file-loading-dots"><div></div><div></div><div></div></div>'
    + '</div></div></div></div>';
  root.appendChild(group.firstChild);
  if (ms < 0) return;
  setTimeout(async () => {
    document.querySelector('[data-automation-id="file-loading-dots"]').remove();
    document.querySelector('[data-automation-id="ariaLiveMessage"]').textContent = window.__RESUME_NAME + ' uploaded';
    await fetch('/test/upload-finished', {method: 'POST', body: '{}'});
  }, ms);
})();
"""

FLOW_JS = """
(() => {
const post = (path, body) => fetch(path, {method: 'POST', body});
const go = (path) => setTimeout(() => { location.href = path; }, 50);
const css = document.createElement('style');
// The fixtures carry no CSS: give the Create Account click filter its real size so it is clickable.
css.textContent = '[data-automation-id="click_filter"]{display:block;width:240px;height:40px}';
document.head.appendChild(css);
const glass = document.querySelector('[data-automation-id="wd-popup-glass"]');
if (glass) {  // job page: the popup appears only after Apply
  glass.remove();
  document.querySelector('[data-automation-id="adventureButton"]').addEventListener('click', (e) => {
    e.preventDefault();
    document.body.appendChild(glass);
  });
}
window.__hiddenSubmitClicks = 0;
document.addEventListener('click', async (e) => {
  if (e.target.closest('[data-automation-id="createAccountSubmitButton"], [data-automation-id="signInSubmitButton"]')) {
    window.__hiddenSubmitClicks++; return;
  }
  const social = e.target.closest('[data-automation-id="AppleSignInButton"], [data-automation-id="GoogleSignInButton"], '
                                  + '[data-automation-id="LinkedInSignInButton"]');
  if (social) { await post('/test/social', social.getAttribute('data-automation-id')); return; }
  if (e.target.closest('[data-automation-id="SignInWithEmailButton"]')) { go('/flow/signin'); return; }
  if (e.target.closest('[data-automation-id="createAccountLink"]')) { go('/flow/create'); return; }
  const filter = e.target.closest('[data-automation-id="click_filter"]');
  if (filter) {
    const v = (id) => { const el = document.querySelector('[data-automation-id="' + id + '"]'); return el ? el.value : null; };
    const box = document.querySelector('[data-automation-id="createAccountCheckbox"]');
    await post('/test/' + filter.getAttribute('aria-label').replace(' ', ''), JSON.stringify({
      email: v('email'), password: v('password'), verify: v('verifyPassword'), honeypot: v('beecatcher'),
      consent: box ? box.checked : null, hiddenSubmitClicks: window.__hiddenSubmitClicks}));
    if (window.__SIGN_IN_ERROR) {
      const err = document.createElement('div');
      err.setAttribute('data-automation-id', 'errorMessage');
      err.textContent = 'Wrong email address or password.';
      document.querySelector('[data-automation-id="signInContent"]').appendChild(err);
      return;
    }
    go('/flow/autofill');
    return;
  }
  if (e.target.closest('[data-automation-id="signInLink"]')) { go('/flow/signin'); return; }
  const next = e.target.closest('[data-automation-id="pageFooterNextButton"]');
  if (next) {
    const text = next.textContent.trim();
    if (text === 'Submit') {
      await post('/wday/cxs/expedia/jobapplication/app-1/finalize', '{}');
      go('/flow/home');
    } else if (text === 'Continue') {
      go(window.__AFTER_AUTOFILL);
    } else if (text === 'Save and Continue' && window.__AFTER_MYINFO) {
      const v = (id) => { const el = document.getElementById(id); return el ? el.value : null; };
      await post('/test/myinfo', JSON.stringify({first: v('name--legalName--firstName'),
        last: v('name--legalName--lastName'), phone: v('phoneNumber--phoneNumber'),
        source: document.getElementById('source--source').textContent.trim()}));
      go(window.__AFTER_MYINFO);
    }
  }
});
document.addEventListener('change', async (e) => {
  const input = e.target.closest('[data-automation-id="resumeUpload"] input[type="file"]');
  if (!input) return;
  await post('/test/upload', input.files[0]);
  go('/flow/autofill-done');
});
})();
"""


def fixture(name: str) -> str:
    return (APPLY_DIR / name).read_text()


class FakeWorkday:
    def __init__(self, after_autofill="/flow/myinfo", sign_in_error=False, job_html=None, chooser=False,
                 defer_fields_ms=None, after_myinfo=None, job_url=JOB_URL, draft_lands="/flow/myinfo",
                 uploading_ms=None):
        self.job_html, self.chooser = job_html, chooser
        self.job_url, self.draft_lands = job_url, draft_lands
        self.setup = (f"window.__AFTER_AUTOFILL = {json.dumps(after_autofill)};"
                      f"window.__DEFER_FIELDS = {json.dumps(defer_fields_ms)};"
                      f"window.__UPLOADING_MS = {json.dumps(uploading_ms)};"
                      f"window.__RESUME_NAME = {json.dumps(RESUME_NAME)};"
                      f"window.__AFTER_MYINFO = {json.dumps(after_myinfo)};"
                      f"window.__SIGN_IN_ERROR = {json.dumps(sign_in_error)};"
                      f"window.__OPTIONS = {json.dumps(OPTIONS)}; window.__PROMPTS = {json.dumps(PROMPTS)};")
        self.posts: dict[str, list] = {}
        self.post_order: list[str] = []
        self.served: list[str] = []

    def page(self, html: str, form_shim: bool = False) -> str:
        scripts = f"<script>{self.setup}</script><script>{FLOW_JS}</script>"
        if form_shim:
            scripts += f"<script>{SHIM_JS}</script><script>{DEFER_JS}</script><script>{UPLOADING_JS}</script>"
        # The fixtures' attached-file placeholder is the test resume (round 7 checks every shown file name).
        html = html.replace("&lt;resume-file-name&gt;", RESUME_NAME)
        return html.replace("</body>", scripts + "</body>")

    async def handle(self, route):
        req = route.request
        url = req.url.split("?")[0]
        path = url[len(HOST):] if url.startswith(HOST) else None
        if req.method == "POST" and path is not None and (path.startswith("/test/") or path.endswith("/finalize")):
            self.posts.setdefault(path, []).append(req.post_data_buffer)
            self.post_order.append(path)
            await route.fulfill(status=200, content_type="application/json", body="{}")
            return
        if req.method != "GET" or req.resource_type != "document" or path is None:
            await route.abort()
            return
        self.served.append(path)
        if url == self.job_url:
            html = self.page(self.job_html or fixture("01_job_start_application_popup.html"))
        elif url == self.job_url + "/apply" and self.job_url != JOB_URL:  # Continue Application (round 6)
            html = self.page(fixture(PAGES[self.draft_lands]), form_shim=self.draft_lands == "/flow/myinfo")
        elif url == JOB_URL + "/apply/autofillWithResume":
            html = self.page(fixture("14_sign_in_chooser.html" if self.chooser else "02_create_account.html"))
        elif path == "/flow/signin":
            html = self.page(fixture("15_sign_in_email.html"))
        elif path == "/flow/create":
            html = self.page(fixture("02_create_account.html"))
        elif path in PAGES:
            html = self.page(fixture(PAGES[path]), form_shim=path == "/flow/myinfo")
        else:
            await route.abort()
            return
        await route.fulfill(status=200, content_type="text/html", body=html)


@pytest.fixture
async def context():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            # Safety net: anything not served by context.route dies here instead of reaching the internet.
            proxy={"server": "http://127.0.0.1:9"},
            # Same as jobapp/browser.py (R27): this Mac's MDM kills Chrome when extensions are disabled.
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"],
        )
        ctx = await browser.new_context()
        await ctx.new_page()  # the anchor window the app's persistent context always has
        try:
            yield ctx
        finally:
            await ctx.close()
            await browser.close()


class OneContext:
    """Stands in for BrowserManager: hands out the throwaway context."""

    def __init__(self, ctx):
        self.ctx = ctx

    async def context(self, portal):
        assert portal == "workday"
        return self.ctx


@pytest.fixture
def resume(tmp_path):
    p = tmp_path / RESUME_NAME
    p.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 40 + b"\n%%EOF\n")
    return p


@pytest.fixture
def adapter(context, settings_factory, resume, fake_keyring):
    async def no_link(host, since, timeout_s=0):
        return None  # no verification email in this fake inbox

    settings = settings_factory(resume_path=resume)
    return WorkdayAdapter(OneContext(context), None, settings=settings, apply_delay=no_sleep,
                          verification_link=no_link)


def job():
    from types import SimpleNamespace
    return SimpleNamespace(id=1, portal="naukri", portal_job_id="041226011455", company=COMPANY,
                           url="https://www.naukri.com/job-listings-x", external_url=JOB_URL,
                           title="Data Scientist III – Loyalty Analytics")


CONSENT_LABEL = "I have read the Expedia Group Global Staffing Privacy Policy."


async def consent_entry(context) -> AnswerEntry:
    """The bank entry for the Create Account consent, keyed by the page's own wording (R17)."""
    p = await context.new_page()
    try:
        await p.set_content(fixture("02_create_account.html"))
        intro = " ".join((await p.eval_on_selector(
            '[data-automation-id="signInContent"] [id="z6621"] [data-automation-id="richText"]',
            "e => e.textContent")).split())
    finally:
        await p.close()
    box = FieldView("createAccountCheckbox", CONSENT_LABEL, "checkbox", (), True, "")
    text = consent_text(box, StepView("Create Account", (box,), False, intro, COMPANY), COMPANY)
    return AnswerEntry(id=50, label=text, answer="Yes", aliases=[], kind="choice")


def steps(site) -> list[str]:
    """The pages up to Submit, which was pressed once. The home page after it may load only once apply is done."""
    [finals] = [b for path, b in site.posts.items() if path.endswith("/finalize")]
    assert finals == [b"{}"]
    return [x for x in site.served if x != "/flow/home"]


async def test_resume_uploaded_byte_for_byte(adapter, context, resume):
    site = FakeWorkday(after_autofill="/flow/myinfo")
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([await consent_entry(context)]))

    assert site.posts["/test/upload"] == [resume.read_bytes()]
    # Account created with the owner's email and the Keychain password; honeypot untouched; the
    # hidden real submit button never clicked (the click filter is).
    created = json.loads(site.posts["/test/CreateAccount"][0])
    assert created["email"] == "owner@example.com"
    assert created["password"] == created["verify"] == accounts.get_or_create_password("expedia")[0]
    assert created["honeypot"] == "" and created["consent"] is True and created["hiddenSubmitClicks"] == 0
    # My Information: "How did you hear about us?" is chosen by owner decision B (round 3); the phone
    # number is asked, and Save and Continue never clicked.
    assert r.outcome == "needs_answer", r.reason
    assert [q.text for q in r.questions] == ["Phone number"]
    assert r.used_entry_ids == (50,)
    assert site.served == ["/en-US/search/job/India---Bangalore/Data-Scientist-III---Loyalty-Analytics_R-111579-1",
                           "/en-US/search/job/India---Bangalore/Data-Scientist-III---Loyalty-Analytics_R-111579-1"
                           "/apply/autofillWithResume", "/flow/autofill", "/flow/autofill-done", "/flow/myinfo"]
    assert "/wday/cxs/expedia/jobapplication/app-1/finalize" not in site.posts
    assert len(context.pages) == 1  # the apply page was closed; only the anchor window is left


async def test_review_step_submits_and_sees_confirmation(adapter, context):
    site = FakeWorkday(after_autofill="/flow/review")
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([await consent_entry(context)]))
    assert r.outcome == "applied", r.reason
    assert site.posts["/wday/cxs/expedia/jobapplication/app-1/finalize"] == [b"{}"]
    assert steps(site)[-1] == "/flow/review"


async def test_sign_in_failure_reports_without_the_password(adapter, context, caplog):
    accounts.set_secret("workday_password:expedia", PASSWORD)
    caplog.set_level(logging.DEBUG)
    site = FakeWorkday(sign_in_error=True)
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([]))

    assert r.outcome == "failed" and r.reason.startswith(f"Workday sign-in failed for {COMPANY}")
    assert r.screenshot  # the form, password masked
    assert "/test/CreateAccount" not in site.posts  # R22: never falls back to Create Account
    signed = json.loads(site.posts["/test/Submit"][0])  # 15's click filter is labelled "Submit"
    assert signed["email"] == "owner@example.com" and signed["password"] == PASSWORD
    assert PASSWORD not in caplog.text and PASSWORD not in repr(r)
    assert site.served[-1] == "/flow/signin"


BOILERPLATE = ("<p>If you have already applied for this role, you do not need to apply again. "
               "We will never ask you to verify your account by email or to pay a fee.</p>")


def job_with_boilerplate() -> str:
    """Fixture 01 with an "already applied" / "verify your account" notice in the header block (next to
    the Apply button) and in the sidebar."""
    html = fixture("01_job_start_application_popup.html")
    header = '<h2 data-automation-id="jobPostingHeader">'
    html = html.replace(header, BOILERPLATE + header, 1)
    return html.replace('<div data-automation-id="jobSidebar">', '<div data-automation-id="jobSidebar">' + BOILERPLATE, 1)


async def test_boilerplate_with_apply_button_still_applies(adapter, context):
    site = FakeWorkday(after_autofill="/flow/review", job_html=job_with_boilerplate())
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([await consent_entry(context)]))  # no Gmail path either
    assert r.outcome == "applied" and r.reason == "", r.reason
    assert site.posts["/wday/cxs/expedia/jobapplication/app-1/finalize"] == [b"{}"]


async def state_of(context, html: str):
    p = await context.new_page()
    await context.route("**/*", lambda route: route.abort())
    try:
        await p.set_content(html)
        return await PlaywrightApplyPage(p).state()
    finally:
        await p.close()


async def test_applied_marker_only_in_header_without_apply_button(context):
    st = await state_of(context, job_with_boilerplate())
    assert st.apply_button and not st.applied_marker and not st.verify
    st = await state_of(context, fixture("13_success_candidate_home.html"))  # "Jobs that you have applied for"
    assert not st.applied_marker and st.success
    html = fixture("01_job_start_application_popup.html")
    start = html.index('<a href="https://expedia.wd108.myworkdayjobs.com/en-US/search/job/India---Bangalore/'
                       'Data-Scientist-III---Loyalty-Analytics_R-111579-1/apply"')
    end = html.index("</a>", start) + 4
    applied = html[:start] + "<span>You've applied for this job</span>" + html[end:]
    st = await state_of(context, applied)
    assert st.applied_marker and not st.apply_button


async def test_chooser_email_sign_in_never_clicks_social(adapter, context):
    accounts.set_secret("workday_password:expedia", PASSWORD)
    site = FakeWorkday(after_autofill="/flow/review", chooser=True)
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([]))
    assert r.outcome == "applied", r.reason
    assert "/test/social" not in site.posts  # Apple / Google / LinkedIn never clicked
    signed = json.loads(site.posts["/test/Submit"][0])
    assert signed == {"email": "owner@example.com", "password": PASSWORD, "verify": None, "honeypot": "",
                      "consent": None, "hiddenSubmitClicks": 0}
    assert "/test/CreateAccount" not in site.posts
    assert site.served[1:4] == [JOB_URL[len(HOST):] + "/apply/autofillWithResume", "/flow/signin", "/flow/autofill"]


async def test_chooser_without_password_creates_account_by_email(adapter, context):
    site = FakeWorkday(after_autofill="/flow/review", chooser=True)
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([await consent_entry(context)]))
    assert r.outcome == "applied", r.reason
    assert "/test/social" not in site.posts and "/test/Submit" not in site.posts
    created = json.loads(site.posts["/test/CreateAccount"][0])
    assert created["password"] == created["verify"] == accounts.get_or_create_password("expedia")[0]
    assert "/flow/signin" in site.served and "/flow/create" in site.served


async def test_chooser_state_and_social_buttons(context):
    st = await state_of(context, fixture("14_sign_in_chooser.html"))
    assert st.auth == "chooser" and not st.verify and not st.container
    st = await state_of(context, fixture("15_sign_in_email.html"))
    assert st.auth == "sign_in" and not st.auth_error


# --- Round 3: the DOM saved on failure ---

async def test_page_html_strips_scripts_and_blanks_passwords(context):
    p = await context.new_page()
    await context.route("**/*", lambda route: route.abort())
    try:
        await p.set_content(
            '<html><head><script>window.secret = "in-a-script";</script></head><body>'
            '<div data-automation-id="signInContent"><input data-automation-id="email" value="owner@example.com">'
            f'<input type="password" data-automation-id="password" value="{PASSWORD}">'
            '<input type="text" id="typed"><div data-automation-id="errorMessage">Wrong password.</div></div>'
            '<script>document.title = "x";</script></body></html>')
        await p.fill('[data-automation-id="password"]', PASSWORD + "-typed")
        await p.fill("#typed", "Pune")
        html = await PlaywrightApplyPage(p).page_html()
    finally:
        await p.close()
    assert html and "Wrong password." in html and 'value="Pune"' in html  # current values kept for debugging
    assert "<script" not in html and "in-a-script" not in html
    assert PASSWORD not in html  # neither the attribute nor the typed value


async def test_sign_in_failure_saves_html_without_the_password(adapter, context):
    accounts.set_secret("workday_password:expedia", PASSWORD)
    site = FakeWorkday(sign_in_error=True)
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([]))
    assert r.outcome == "failed" and r.page_html and "Wrong email address or password." in r.page_html
    assert PASSWORD not in r.page_html and "<script" not in r.page_html


# --- Round 4 (live Haleon): wait for a step's fields to render ---

async def test_waits_for_late_fields_then_fills_and_continues(adapter, context):
    site = FakeWorkday(defer_fields_ms=2000, after_myinfo="/flow/review")
    await context.route("**/*", site.handle)
    bank = AnswerBank([await consent_entry(context), *NAMES, HEAR,
                       AnswerEntry(id=8, label="Phone number", answer="9876543210", aliases=["phone number"])])
    r = await adapter.apply(job(), bank)
    assert r.outcome == "applied", r.reason
    [saved] = [json.loads(b) for b in site.posts["/test/myinfo"]]  # what My Information held at Save and Continue
    assert saved == {"first": "Jane", "last": "Doe", "phone": "9876543210", "source": "Company Career Site"}
    assert steps(site)[-2:] == ["/flow/myinfo", "/flow/review"]


async def test_fields_that_never_render_fail_without_next(adapter, context, monkeypatch):
    monkeypatch.setattr(adapter_mod, "FIELDS_TIMEOUT_S", 3.0)
    site = FakeWorkday(defer_fields_ms=-1, after_myinfo="/flow/review")
    await context.route("**/*", site.handle)
    r = await adapter.apply(job(), AnswerBank([await consent_entry(context), *NAMES, HEAR]))
    assert r.outcome == "failed" and r.reason == f"{COMPANY}: the My Information step showed no fields"
    assert "/test/myinfo" not in site.posts and site.served[-1] == "/flow/myinfo"
    assert r.screenshot and r.page_html


# --- Round 6 (live Cisco): a saved draft shows "Continue Application" ---

CISCO_JOB_URL = f"{HOST}/en-US/Cisco_Careers/job/Bangalore%2C-India/Data-Engineer_2029407-1"


def cisco_job():
    from types import SimpleNamespace
    return SimpleNamespace(id=2, portal="naukri", portal_job_id="x", company="Cisco", url="https://www.naukri.com/x",
                           external_url=CISCO_JOB_URL, title="Data Engineer")


async def test_draft_job_page_reads_continue_application(context):
    st = await state_of(context, fixture("17_job_continue_application.html"))
    assert st.apply_button and st.draft and st.requisition == "2029407" and not st.applied_marker


async def test_draft_continue_application_resumes_mid_flow_and_reaches_review(adapter, context):
    site = FakeWorkday(job_url=CISCO_JOB_URL, job_html=fixture("17_job_continue_application.html"),
                       after_myinfo="/flow/review")
    await context.route("**/*", site.handle)
    bank = AnswerBank([*NAMES, HEAR, AnswerEntry(id=8, label="Phone number", answer="9876543210",
                                                 aliases=["phone number"])])
    r = await adapter.apply(cisco_job(), bank)
    assert r.outcome == "applied", r.reason
    assert steps(site) == [CISCO_JOB_URL[len(HOST):], CISCO_JOB_URL[len(HOST):] + "/apply", "/flow/review"]
    [saved] = [json.loads(b) for b in site.posts["/test/myinfo"]]
    assert saved["first"] == "Jane" and saved["phone"] == "9876543210"
    assert "/test/upload" not in site.posts and "/test/CreateAccount" not in site.posts


# --- Round 7 (review): the draft dialog, file names on Review ---

RESUME_DIALOG = """<html><body><div role="dialog" aria-modal="true"><h2>  Welcome back  </h2>
<p>You have an application in progress for this job.</p>
<button data-automation-id="startOver" onclick="window.__clicked = 'start over'">
   Start Over
</button>
<button data-automation-id="continue" onclick="window.__clicked = 'continue'">
   Continue
</button></div></body></html>"""

NOTICE_DIALOG = """<html><body><div role="dialog"><p>We have updated our privacy terms.</p>
<button onclick="window.__clicked = 'continue'">Continue</button></div></body></html>"""


async def test_continue_draft_clicks_only_continue(context):
    p = await context.new_page()
    await context.route("**/*", lambda route: route.abort())
    try:
        await p.set_content(RESUME_DIALOG)
        driver = PlaywrightApplyPage(p)
        st = await driver.state()
        assert st.resume_dialog and st.dialog_draft and "application in progress" in st.dialog_text
        await driver.continue_draft()
        assert await p.evaluate("window.__clicked") == "continue"
    finally:
        await p.close()


async def test_notice_dialog_with_continue_is_not_a_draft_dialog(context):
    st = await state_of(context, NOTICE_DIALOG)
    assert st.resume_dialog and not st.dialog_draft and st.dialog_text == \
        "We have updated our privacy terms. Continue"


async def test_review_file_names_are_read(context):
    st = await state_of(context, fixture("12_review.html"))
    assert st.file_names == ("<resume-file-name>",)


# --- Round 10 (live Haleon): Save and Continue only once the resume upload has finished ---

async def test_next_waits_for_a_resume_upload_still_in_progress(adapter, context):
    site = FakeWorkday(uploading_ms=8000, after_myinfo="/flow/review")  # longer than filling the step
    await context.route("**/*", site.handle)
    bank = AnswerBank([await consent_entry(context), *NAMES, HEAR,
                       AnswerEntry(id=8, label="Phone number", answer="9876543210", aliases=["phone number"])])
    r = await adapter.apply(job(), bank)
    assert r.outcome == "applied", r.reason
    order = site.post_order
    assert "/test/upload-finished" in order and order.index("/test/upload-finished") < order.index("/test/myinfo")


async def test_upload_that_never_finishes_fails_without_next(adapter, context, monkeypatch):
    monkeypatch.setattr(adapter_mod, "UPLOAD_FINISH_TIMEOUT_S", 3.0)
    site = FakeWorkday(uploading_ms=-1, after_myinfo="/flow/review")
    await context.route("**/*", site.handle)
    bank = AnswerBank([await consent_entry(context), *NAMES, HEAR,
                       AnswerEntry(id=8, label="Phone number", answer="9876543210", aliases=["phone number"])])
    r = await adapter.apply(job(), bank)
    assert r.outcome == "failed" and r.reason == "The resume upload did not finish"
    assert "/test/myinfo" not in site.posts and site.served[-1] == "/flow/myinfo"
