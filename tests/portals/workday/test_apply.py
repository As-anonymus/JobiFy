"""WorkdayAdapter.apply against a fake page driver: the flow's decisions, no browser.

`FakeSite` stands in for `PlaywrightApplyPage`: it serves scripted page states (job page, the
"Start Your Application" popup, Create Account / Sign In, the apply steps, Candidate Home) and records
every action the adapter takes. Steps are filled by the real `fill_step` through a recording field
driver, so unknown / filled answers come from the real step engine.
"""
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jobapp import gmail
from jobapp.answers import AnswerBank
from jobapp.models import AnswerEntry
from jobapp.portals.base import supports_apply
from jobapp.portals.workday import adapter as adapter_mod
from jobapp.portals.workday import accounts
from jobapp.portals.workday.adapter import WorkdayAdapter
from jobapp.portals.workday.apply_page import PageState
from jobapp.portals.workday.form import FieldView, FillError, StepView, consent_text, fill_step
from helpers import no_sleep

COMPANY = "Expedia Group"
TENANT = "expedia"
JOB_URL = ("https://expedia.wd108.myworkdayjobs.com/en-US/search/job/India---Bangalore/"
           "Data-Scientist-III---Loyalty-Analytics_R-111579-1")
NOW = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
PASSWORD = "Zq7!secret-Pw#91"

SOURCES = ("Company Career Site", "Job Advert/Job Board")
WORKED = "Have you ever worked at Expedia or any of its affiliates?"
SOURCE = FieldView("source--source", "How Did You Hear About Us?", "choice", SOURCES, True, "")
WORKED_Q = FieldView("primaryQuestionnaire--q1", WORKED, "choice", ("Yes", "No"), True, "")

MY_INFO = ("applyFlowMyInfoPage", StepView("My Information", (SOURCE,), False))
MY_EXP = ("applyFlowMyExpPage", StepView("My Experience", (), False))
QUESTIONS = ("applyFlowPrimaryQuestionsPage", StepView("Application Questions", (WORKED_Q,), False))
REVIEW = ("applyFlowReviewPage", StepView("Review", (), True))
STEPS = [MY_INFO, MY_EXP, QUESTIONS, REVIEW]

CONSENT_LABEL = "I have read the Expedia Group Global Staffing Privacy Policy."
CONSENT_INTRO = "When you create an Expedia Group Candidate Home account, ..."


def consent_question() -> str:
    field = FieldView("createAccountCheckbox", CONSENT_LABEL, "checkbox", (), True, "")
    return consent_text(field, StepView("Create Account", (field,), False, CONSENT_INTRO, COMPANY), COMPANY)


HEAR = AnswerEntry(id=1, label="How did you hear about us", answer="Company Career Site",
                   aliases=["how did you hear about us"], kind="choice")
WORKED_A = AnswerEntry(id=2, label=WORKED, answer="No", aliases=[], kind="choice")
CONSENT_A = AnswerEntry(id=3, label=consent_question(), answer="Yes", aliases=[], kind="choice")


def full_bank(*extra) -> AnswerBank:
    return AnswerBank([HEAR, WORKED_A, CONSENT_A, *extra])


class FieldDriver:
    """fill_step's DOM actions, recorded on the site."""

    def __init__(self, site):
        self.site = site

    async def type_text(self, f, v): self.site.actions.append(("type", f.automation_id, v))
    async def clear_text(self, f): self.site.actions.append(("clear", f.automation_id))
    async def choose_option(self, f, v): self.site.actions.append(("choose", f.automation_id, v))
    async def prompt_options(self, f, s): return ()
    async def choose_prompt(self, f, s, label): self.site.actions.append(("pick", f.automation_id, label))
    async def check(self, f): self.site.actions.append(("check", f.automation_id))
    async def set_date(self, f, d, m, y): self.site.actions.append(("date", f.automation_id))


class FakeSite:
    def __init__(self, *, auth="create_account", requisition="R-111579", captcha=False, applied=False,
                 steps=STEPS, sign_in_ok=True, after_create="flow", after_apply="popup", stuck_at=None,
                 field_error="", no_confirmation=False, read_error_at=None, unsupported_at=None,
                 next_text=None):
        self.auth, self.requisition, self.captcha, self.applied = auth, requisition, captcha, applied
        self.steps, self.sign_in_ok, self.after_create, self.after_apply = list(steps), sign_in_ok, after_create, after_apply
        self.stuck_at, self.field_error, self.no_confirmation = stuck_at, field_error, no_confirmation
        self.read_error_at, self.unsupported_at, self.next_text = read_error_at, unsupported_at, next_text or {}
        self.actions: list[tuple] = []
        self.screen = "blank"
        self.signed_in = False
        self.uploaded = False
        self.step_i = -1  # -1: Autofill with Resume
        self.closed = False
        self.typed_passwords: list[str] = []

    # --- state ---
    def _step(self):
        if self.step_i < 0:
            return "applyFlowAutoFillPage", StepView("Autofill with Resume", (), False)
        return self.steps[self.step_i]

    async def state(self) -> PageState:
        s = self.screen
        if s == "job":
            return PageState(url=JOB_URL, apply_button=True, requisition=self.requisition,
                             captcha=self.captcha, applied_marker=self.applied)
        if s == "popup":
            return PageState(url=JOB_URL, popup=True, autofill_link=True, requisition=self.requisition)
        if s == "limit":
            return PageState(url=JOB_URL, page_error="You have reached the maximum number of applications.")
        if s in ("create_account", "sign_in", "sign_in_error"):
            return PageState(url=JOB_URL + "/apply/autofillWithResume", auth="sign_in" if s != "create_account" else s,
                             auth_error="Wrong email address or password." if s == "sign_in_error" else "",
                             consent_label=CONSENT_LABEL if s == "create_account" else "",
                             consent_intro=CONSENT_INTRO if s == "create_account" else "")
        if s == "verify":
            return PageState(url=JOB_URL + "/apply", verify=True)
        if s == "verified":
            return PageState(url="https://expedia.wd108.myworkdayjobs.com/verified")
        if s == "flow":
            container, step = self._step()
            text = self.next_text.get(step.title) or (
                "Submit" if step.is_review else "Continue" if self.step_i < 0 else "Save and Continue")
            return PageState(url=JOB_URL + "/apply", container=container, title=step.title, next_text=text,
                             next_enabled=True, upload_done=self.uploaded, signed_in=True,
                             field_errors=self.field_error if self.stuck_at == step.title else "")
        if s == "success":
            return PageState(url="https://expedia.wd108.myworkdayjobs.com/search/userHome",
                             success=not self.no_confirmation)
        return PageState()

    # --- actions ---
    async def goto(self, url):
        self.actions.append(("goto", url))
        self.screen = "job" if url == JOB_URL else "verified"

    async def click_apply(self):
        self.actions.append(("apply",))
        self.screen = self.after_apply

    async def choose_autofill(self):
        self.actions.append(("autofill",))
        self.screen = "flow" if self.signed_in else self.auth

    async def show_sign_in(self):
        self.actions.append(("show_sign_in",))
        self.screen = "sign_in"

    async def show_create_account(self):
        self.actions.append(("show_create_account",))
        self.screen = "create_account"

    async def tick_consent(self):
        self.actions.append(("tick_consent",))

    async def create_account(self, email, password):
        self.actions.append(("create", email))
        self.typed_passwords.append(password)
        logging.getLogger("jobapp.test.fake").debug("create account typed")
        self.screen = self.after_create
        self.signed_in = self.after_create == "flow"

    async def sign_in(self, email, password):
        self.actions.append(("sign_in", email))
        self.typed_passwords.append(password)
        self.screen = "flow" if self.sign_in_ok else "sign_in_error"
        self.signed_in = self.sign_in_ok

    async def upload_resume(self, path):
        with open(path, "rb") as fh:
            self.actions.append(("upload", fh.read()))
        self.uploaded = True

    async def read_step(self, company):
        container, step = self._step()
        self.actions.append(("read", step.title, company))
        if self.read_error_at == step.title:
            raise FillError("Reading options changed 'How Did You Hear About Us?'")
        return replace(step, company=company)

    async def fill_step(self, step, bank, delay, company):
        self.actions.append(("fill", step.title))
        if self.unsupported_at == step.title:
            from jobapp.portals.workday.form import FillOutcome
            return FillOutcome((), (), "'Languages' cannot be filled (unsupported field)")
        return await fill_step(FieldDriver(self), step, bank, delay, company=company)

    async def click_next(self):
        _, step = self._step()
        self.actions.append(("next", step.title))
        if self.stuck_at == step.title:
            return
        self.step_i += 1

    async def click_submit(self):
        self.actions.append(("submit", self._step()[1].title))
        self.screen = "success"

    async def screenshot(self):
        return b"png"

    async def close(self):
        self.closed = True


def names(site):
    return [a[0] for a in site.actions]


@pytest.fixture
def resume(tmp_path):
    p = tmp_path / "Resume.pdf"
    p.write_bytes(b"%PDF-1.4 resume \x00\xff bytes")
    return p


@pytest.fixture
def make(settings_factory, resume, fake_keyring, monkeypatch):
    monkeypatch.setattr(adapter_mod, "POLL_SECONDS", 0.001)
    monkeypatch.setattr(adapter_mod, "STATE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(adapter_mod, "NEXT_TIMEOUT_S", 0.05)
    monkeypatch.setattr(adapter_mod, "SUCCESS_TIMEOUT_S", 0.05)

    def build(site, *, link=None, link_error=None, resume_path=None):
        calls = []

        async def verification_link(host, since):
            calls.append((host, since))
            if link_error is not None:
                raise link_error
            return link

        async def open_page():
            site.opened = True
            return site

        settings = settings_factory(resume_path=resume_path or resume)
        ad = WorkdayAdapter(None, None, settings=settings, apply_delay=no_sleep, apply_page=open_page,
                            verification_link=verification_link, now=lambda: NOW)
        ad.link_calls = calls
        return ad

    return build


def job(**kw):
    values = dict(id=7, portal="workday", portal_job_id="expedia:R-111579", url=JOB_URL, external_url=None,
                  company=COMPANY, title="Data Scientist III – Loyalty Analytics")
    values.update(kw)
    return SimpleNamespace(**values)


def store_password():
    accounts.set_secret(f"workday_password:{TENANT}", PASSWORD)


# --- Brief tests ---

async def test_missing_resume_fails_before_signin(make, tmp_path):
    site = FakeSite()
    missing = tmp_path / "nope" / "Resume.pdf"
    r = await make(site, resume_path=missing).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"Resume file not found: {missing}"
    assert site.actions == [] and not getattr(site, "opened", False)
    assert not accounts.has_password(TENANT)


async def test_verification_timeout_keeps_password(make):
    site = FakeSite(after_create="verify")
    ad = make(site, link=None)
    r = await ad.apply(job(), full_bank())
    assert r.outcome == "failed"
    assert r.reason == f"Verify your email for {COMPANY}: no Workday email within 3 min"
    assert r.screenshot == b"png"
    assert accounts.has_password(TENANT)  # kept for the next try
    assert ad.link_calls == [("expedia.wd108.myworkdayjobs.com", NOW)]
    assert "upload" not in names(site) and site.closed


async def test_existing_password_signs_in_not_creates(make):
    store_password()
    site = FakeSite(auth="create_account")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied"
    assert "create" not in names(site) and "tick_consent" not in names(site)
    assert ("show_sign_in",) in site.actions and ("sign_in", "owner@example.com") in site.actions
    assert site.typed_passwords == [PASSWORD]


async def test_unknown_on_step_three_returns_needs_answer_without_next(make):
    store_password()
    site = FakeSite()
    r = await make(site).apply(job(), AnswerBank([HEAR]))
    assert r.outcome == "needs_answer"
    assert [q.text for q in r.questions] == [WORKED]
    assert r.used_entry_ids == (1,)
    nexts = [a[1] for a in site.actions if a[0] == "next"]
    assert nexts == ["Autofill with Resume", "My Information", "My Experience"]
    assert "submit" not in names(site)
    assert ("choose", "source--source", "Company Career Site") in site.actions


async def test_submit_only_on_review_step(make, resume):
    site = FakeSite()
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied" and r.reason == ""
    assert [a for a in site.actions if a[0] == "submit"] == [("submit", "Review")]
    nexts = [a[1] for a in site.actions if a[0] == "next"]
    assert nexts == ["Autofill with Resume", "My Information", "My Experience", "Application Questions"]
    # every step read before acting; Submit is the last action
    assert names(site)[-1] == "submit"
    assert ("upload", resume.read_bytes()) in site.actions
    assert set(r.used_entry_ids) == {1, 2, 3}
    # account was created with the owner's email, consent ticked from the saved exact answer
    assert ("create", "owner@example.com") in site.actions and ("tick_consent",) in site.actions
    assert site.typed_passwords == [accounts.get_or_create_password(TENANT)[0]]


async def test_submit_button_on_non_review_step_is_never_clicked(make):
    store_password()
    site = FakeSite(next_text={"Application Questions": "Submit"})
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "Submit" in r.reason
    assert "submit" not in names(site)
    assert ("next", "Application Questions") not in site.actions


async def test_review_with_unexpected_heading_never_submits(make):
    store_password()
    site = FakeSite(steps=[MY_INFO, ("applyFlowReviewPage", StepView("Summary", (), True))])
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "Review" in r.reason
    assert "submit" not in names(site)


async def test_already_applied_returns_applied(make):
    site = FakeSite(applied=True)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied" and r.reason == "Already applied on Workday"
    assert names(site) == ["goto"]


async def test_captcha_fails_job_not_portal(make):
    site = FakeSite(captcha=True)
    r = await make(site).apply(job(), full_bank())  # no PortalNeedsLogin raised
    assert r.outcome == "failed" and r.reason == f"CAPTCHA on {COMPANY} — apply manually"
    assert r.screenshot == b"png"
    assert "apply" not in names(site)


async def test_wrong_requisition_fails_without_apply(make):
    site = FakeSite(requisition="R-999999")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason.startswith("Page is not this job")
    assert "apply" not in names(site) and site.closed


# --- Rulings and the rest of the flow ---

async def test_posting_suffix_and_naukri_handoff_use_external_url(make):
    site = FakeSite()
    handoff = job(portal="naukri", portal_job_id="041226011455", url="https://www.naukri.com/job-listings-x",
                  external_url=JOB_URL)
    r = await make(site).apply(handoff, full_bank())
    assert r.outcome == "applied"
    assert site.actions[0] == ("goto", JOB_URL)


async def test_sign_in_error_fails_and_never_creates(make):
    store_password()
    site = FakeSite(auth="sign_in", sign_in_ok=False)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"Workday sign-in failed for {COMPANY}"
    assert "create" not in names(site) and "show_create_account" not in names(site)
    assert r.screenshot == b"png"


async def test_password_never_logged_or_reported(make, caplog):
    store_password()
    caplog.set_level(logging.DEBUG)
    site = FakeSite(auth="sign_in", sign_in_ok=False)
    r = await make(site).apply(job(), full_bank())
    assert site.typed_passwords == [PASSWORD]
    assert PASSWORD not in caplog.text
    assert PASSWORD not in repr(r)
    # an exception carrying the password is scrubbed from the reason
    site = FakeSite(auth="sign_in")

    async def boom(email, password):
        raise RuntimeError(f"fill({password!r}) failed")
    site.sign_in = boom
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and PASSWORD not in r.reason and PASSWORD not in caplog.text


async def test_gmail_not_connected(make):
    site = FakeSite(after_create="verify")
    r = await make(site, link_error=gmail.GmailNotConnected("Gmail is not connected")).apply(job(), full_bank())
    assert r.outcome == "failed"
    assert r.reason == f"Connect Gmail in More → Connections to finish {COMPANY} sign-up"
    assert accounts.has_password(TENANT)


async def test_verification_link_opened_then_signs_in(make):
    site = FakeSite(after_create="verify", auth="create_account")
    link = "https://expedia.wd108.myworkdayjobs.com/search/activate?token=abc"
    ad = make(site, link=link)
    r = await ad.apply(job(), full_bank())
    assert r.outcome == "applied"
    gotos = [a[1] for a in site.actions if a[0] == "goto"]
    assert gotos == [JOB_URL, link, JOB_URL]
    assert names(site).count("create") == 1  # second pass signs in with the kept password
    assert ("sign_in", "owner@example.com") in site.actions


async def test_create_account_consent_asked_before_any_password(make):
    site = FakeSite()
    r = await make(site).apply(job(), AnswerBank([HEAR, WORKED_A]))
    assert r.outcome == "needs_answer"
    assert [q.text for q in r.questions] == [consent_question()]
    assert "create" not in names(site) and "tick_consent" not in names(site)
    assert not accounts.has_password(TENANT)


async def test_limit_message_after_apply_fails_with_text(make):
    site = FakeSite(after_apply="limit")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "You have reached the maximum number of applications."
    assert r.screenshot == b"png"
    assert names(site).count("apply") == 1  # never retried


async def test_stuck_step_fails_with_inline_error(make):
    store_password()
    site = FakeSite(stuck_at="My Information", field_error="Error: The field Phone Number is required.")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Error: The field Phone Number is required."
    assert r.screenshot == b"png"
    assert "submit" not in names(site)


async def test_stuck_step_without_error_text(make):
    store_password()
    site = FakeSite(stuck_at="My Experience")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Workday did not move past 'My Experience'"


async def test_unsupported_step_fails_with_screenshot(make):
    store_password()
    site = FakeSite(unsupported_at="My Experience")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "'Languages' cannot be filled (unsupported field)"
    assert r.screenshot == b"png"
    assert ("next", "My Experience") not in site.actions


async def test_read_error_fails_with_reason(make):
    store_password()
    site = FakeSite(read_error_at="My Information")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Reading options changed 'How Did You Hear About Us?'"
    assert r.screenshot == b"png"


async def test_submitted_without_confirmation(make):
    store_password()
    site = FakeSite(no_confirmation=True)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Submitted but no confirmation seen"
    assert r.screenshot == b"png"
    assert names(site).count("submit") == 1


async def test_too_many_steps(make):
    store_password()
    many = [(f"applyFlowExtra{i}Page", StepView(f"Extra {i}", (), False)) for i in range(13)] + [REVIEW]
    site = FakeSite(steps=many)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "12" in r.reason
    assert "submit" not in names(site)


async def test_unrecognised_page_after_apply_fails(make):
    site = FakeSite(after_apply="blank")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.screenshot == b"png"
    assert "create" not in names(site) and "sign_in" not in names(site)


async def test_page_closed_even_on_unexpected_error(make):
    site = FakeSite()

    async def boom():
        raise RuntimeError("chrome went away")
    site.click_apply = boom
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "chrome went away" in r.reason and site.closed


def test_supports_apply():
    assert supports_apply(WorkdayAdapter(None, None))
