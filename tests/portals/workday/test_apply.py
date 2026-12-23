"""WorkdayAdapter.apply against a fake page driver: the flow's decisions, no browser.

`FakeSite` stands in for `PlaywrightApplyPage`: it serves scripted page states (job page, the
"Start Your Application" popup, Create Account / Sign In, the apply steps, Candidate Home) and records
every action the adapter takes. Steps are filled by the real `fill_step` through a recording field
driver, so unknown / filled answers come from the real step engine.
"""
import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jobapp import gmail
from jobapp.answers import AnswerBank
from jobapp.models import AnswerEntry
from jobapp.portals.base import supports_apply
from jobapp.history import History, Work
from jobapp.topics import Topics
from jobapp.portals.workday import adapter as adapter_mod
from jobapp.portals.workday import accounts
from jobapp.portals.workday.adapter import WorkdayAdapter
from jobapp.portals.workday.apply_page import PageState
from jobapp.portals.workday.form import AutoChosen, FieldView, FillError, StepView, consent_text, fill_step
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
# Round 4: a form step always shows fields; this one is optional and prefilled, so nothing is filled.
JOB_TITLE = FieldView("workExperience-1--jobTitle", "Job Title", "text", (), False, "Data Scientist")
MY_EXP = ("applyFlowMyExpPage", StepView("My Experience", (JOB_TITLE,), False))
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
    async def prompt_options(self, f, s):
        if (hit := self.site.auto_pick.get(s)) is not None:  # round 5: chooses its single hit on Enter
            self.site.actions.append(("auto", f.automation_id, hit))
            raise AutoChosen(f.label, hit)
        return ()
    async def choose_prompt(self, f, s, label): self.site.actions.append(("pick", f.automation_id, label))
    async def remove_pill(self, f, label): self.site.actions.append(("unpick", f.automation_id, label))
    async def check(self, f): self.site.actions.append(("check", f.automation_id))
    async def set_date(self, f, d, m, y): self.site.actions.append(("date", f.automation_id))
    async def attach_file(self, f, path): self.site.actions.append(("attach", f.automation_id, path))


class FakeSite:
    def __init__(self, *, auth="create_account", requisition="R-111579", captcha=False, applied=False,
                 steps=STEPS, sign_in_ok=True, after_create="flow", after_apply="popup", stuck_at=None,
                 field_error="", no_confirmation=False, read_error_at=None, unsupported_at=None,
                 next_text=None, loaded=True, applied_button=False, verify_on_form=False, create_error="",
                 upload_name="", landing_error="", job_urls=(JOB_URL,), chooser=False, unread_controls_at=None,
                 fields_after=None, fields_never_at=None, auto_pick=None, draft_at=None, draft_session=True,
                 resume_dialog=False, dialog_text="You have an application in progress.", dialog_draft=True,
                 files_at=None, loading_at=None, churn_at=None, reread_at=None):
        # Round 7 (review): the resume dialog's text, whether it reads as a saved application, the file
        # names each step shows, steps that never stop loading or whose field count keeps changing
        self.dialog_text, self.dialog_draft = dialog_text, dialog_draft
        self.files_at, self.loading_at, self.churn_at = dict(files_at or {}), loading_at, churn_at
        self.churn = 0
        self.reread_at = reread_at  # round 11: this step's first fill ticks "I currently work here"
        self.auto_pick = dict(auto_pick or {})
        # Round 6 (Cisco): a saved draft shows "Continue Application" and resumes at `draft_at`
        self.draft_at, self.draft_session, self.resume_dialog = draft_at, draft_session, resume_dialog
        self.unread_controls_at = unread_controls_at
        # Round 4: step title -> how many state() reads show its container before its fields render
        self.fields_after = dict(fields_after or {})
        self.fields_never_at = fields_never_at
        self.reads_before_fields: dict[str, int] = {}
        self.read_at_field_count: list[tuple[str, int]] = []
        self.chooser = chooser
        self.auth, self.requisition, self.captcha, self.applied = auth, requisition, captcha, applied
        self.steps, self.sign_in_ok, self.after_create, self.after_apply = list(steps), sign_in_ok, after_create, after_apply
        self.stuck_at, self.field_error, self.no_confirmation = stuck_at, field_error, no_confirmation
        self.read_error_at, self.unsupported_at, self.next_text = read_error_at, unsupported_at, next_text or {}
        self.loaded, self.applied_button, self.verify_on_form = loaded, applied_button, verify_on_form
        self.create_error, self.upload_name, self.landing_error = create_error, upload_name, landing_error
        self.job_urls = job_urls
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

    def _loading(self, step) -> bool:
        """loading_at: the step arrives ready, then its loading overlay comes back and stays."""
        if step.title != self.loading_at:
            return False
        self.churn += 1
        return self.churn > 1

    def _field_count(self, step) -> int:
        if step.title == self.churn_at:
            self.churn += 1
            return self.churn
        if step.is_review or self.step_i < 0 or step.title == self.fields_never_at:
            return 0
        if self.unread_controls_at == step.title:
            return 3  # rendered, but read_step cannot read them (see read_step)
        seen = self.reads_before_fields.get(step.title, 0)
        if seen < self.fields_after.get(step.title, 0):
            self.reads_before_fields[step.title] = seen + 1
            return 0
        return len(step.fields)

    async def state(self) -> PageState:
        s = self.screen
        if s == "job":
            if not self.loaded:
                return PageState(url=JOB_URL)
            return PageState(url=JOB_URL, apply_button=not self.applied or self.applied_button,
                             requisition=self.requisition, captcha=self.captcha, applied_marker=self.applied,
                             draft=self.draft_at is not None)
        if s == "resume_dialog":
            return PageState(url=JOB_URL + "/apply", resume_dialog=True, dialog_text=self.dialog_text,
                             dialog_draft=self.dialog_draft)
        if s == "popup":
            return PageState(url=JOB_URL, popup=True, autofill_link=True, requisition=self.requisition)
        if s == "limit":
            return PageState(url=JOB_URL, page_error="You have reached the maximum number of applications.")
        if s in ("create_account", "sign_in", "sign_in_error", "create_error"):
            auth = "create_account" if s in ("create_account", "create_error") else "sign_in"
            error = ("Wrong email address or password." if s == "sign_in_error"
                     else self.create_error if s == "create_error" else "")
            return PageState(url=JOB_URL + "/apply/autofillWithResume", auth=auth, auth_error=error,
                             verify=self.verify_on_form,
                             consent_label=CONSENT_LABEL if auth == "create_account" else "",
                             consent_intro=CONSENT_INTRO if auth == "create_account" else "")
        if s == "chooser":  # Haleon: social buttons + "Sign in with email", no form yet
            return PageState(url=JOB_URL + "/apply/autofillWithResume", auth="chooser")
        if s == "verify":
            return PageState(url=JOB_URL + "/apply", verify=True)
        if s == "verified":
            return PageState(url=self.landing_url, field_errors=self.landing_error)
        if s == "flow":
            container, step = self._step()
            text = self.next_text.get(step.title) or (
                "Submit" if step.is_review else "Continue" if self.step_i < 0 else "Save and Continue")
            return PageState(url=JOB_URL + "/apply", container=container, title=step.title, next_text=text,
                             next_enabled=True, upload_done=self.uploaded, signed_in=True,
                             upload_name=self.upload_name if self.uploaded else "",
                             control_count=5 if self.unread_controls_at == step.title else 0,
                             field_count=self._field_count(step),
                             loading=self._loading(step),
                             file_names=tuple(self.files_at.get(step.title, ())),
                             field_errors=self.field_error if self.stuck_at == step.title else "")
        if s == "success":
            return PageState(url="https://expedia.wd108.myworkdayjobs.com/search/userHome",
                             success=not self.no_confirmation)
        return PageState()

    # --- actions ---
    async def goto(self, url):
        self.actions.append(("goto", url))
        if url in self.job_urls:
            self.screen = "job"
        else:
            self.screen, self.landing_url = "verified", url

    async def click_apply(self):
        self.actions.append(("apply",))
        if self.draft_at is not None:
            self.step_i = next((i for i, (_, st) in enumerate(self.steps) if st.title == self.draft_at), -1)
            self.uploaded = True  # the draft keeps its resume
            self.upload_name = self.upload_name or "Resume.pdf"
            self.signed_in = self.draft_session
            after = "flow" if self.draft_session else "chooser" if self.chooser else "sign_in"
            self.screen = "resume_dialog" if self.resume_dialog else after
            self._after_dialog = after
            return
        self.screen = self.after_apply
        if self.resume_dialog:  # a dialog after a plain Apply (not a draft)
            self.screen, self._after_dialog = "resume_dialog", self.after_apply

    async def continue_draft(self):
        self.actions.append(("continue_draft",))
        self.screen = self._after_dialog

    async def choose_autofill(self):
        self.actions.append(("autofill",))
        self.screen = "flow" if self.signed_in else "chooser" if self.chooser else self.auth

    async def choose_email_sign_in(self):
        self.actions.append(("choose_email",))
        self.screen = "sign_in"  # Haleon's email form is the Sign In form (15_sign_in_email.html)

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
        self.screen = "create_error" if self.create_error else self.after_create
        self.signed_in = self.screen == "flow"

    async def sign_in(self, email, password):
        self.actions.append(("sign_in", email))
        self.typed_passwords.append(password)
        self.screen = "flow" if self.sign_in_ok else "sign_in_error"
        self.signed_in = self.sign_in_ok

    async def upload_resume(self, path):
        with open(path, "rb") as fh:
            self.actions.append(("upload", fh.read()))
        self.uploaded = True
        self.upload_name = self.upload_name or path.rsplit("/", 1)[-1]

    async def read_step(self, company):
        container, step = self._step()
        self.actions.append(("read", step.title, company))
        if self.read_error_at == step.title:
            raise FillError("Reading options changed 'How Did You Hear About Us?'")
        rendered = (step.title not in (self.fields_never_at, self.unread_controls_at)
                    and self.reads_before_fields.get(step.title, 0) >= self.fields_after.get(step.title, 0))
        if not rendered:  # the live Haleon bug: the container is up, its fields are not
            step = replace(step, fields=())
        return replace(step, company=company)

    async def fill_step(self, step, bank, delay, company, tenant="", resume=None):
        self.actions.append(("fill", step.title))
        self.fill_tenant, self.fill_resume = tenant, resume
        if self.unsupported_at == step.title:
            from jobapp.portals.workday.form import FillOutcome
            return FillOutcome((), (), "'Languages' cannot be filled (unsupported field)")
        if self.reread_at == step.title:
            from jobapp.portals.workday.form import FillOutcome
            self.reread_at = None
            return FillOutcome((), (), None, reread=True)
        return await fill_step(FieldDriver(self), step, bank, delay, company=company, tenant=tenant)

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

    async def page_html(self):
        typed = self.typed_passwords[-1] if self.typed_passwords else ""
        return f'<html><body><input type="password" value="{typed}"><p>{self.screen}</p></body></html>'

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
    monkeypatch.setattr(adapter_mod, "VERIFY_SETTLE_S", 0.02)
    monkeypatch.setattr(adapter_mod, "FIELDS_TIMEOUT_S", 0.3, raising=False)
    monkeypatch.setattr(adapter_mod, "FIELDS_STABLE_S", 0.01, raising=False)

    def build(site, *, link=None, link_error=None, resume_path=None, links=None):
        calls = []
        answers = list(links) if links is not None else None

        async def verification_link(host, since, timeout_s):
            calls.append((host, since, timeout_s))
            if link_error is not None:
                raise link_error
            return answers.pop(0) if answers is not None else link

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
    assert [c[:2] for c in ad.link_calls] == [("expedia.wd108.myworkdayjobs.com", NOW)]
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
    assert [q.text for q in r.questions] == [WORKED]  # no "Previously worked…" seed in this bank
    assert r.used_entry_ids == ()  # the source is chosen by owner decision B, not the bank (round 3)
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
    assert set(r.used_entry_ids) == {2, 3}  # source by owner decision B (round 3)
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
    assert r.outcome == "failed" and r.reason == f"Workday sign-in failed for {COMPANY}: Wrong email address or password."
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
    many = [(f"applyFlowExtra{i}Page", StepView(f"Extra {i}", (JOB_TITLE,), False)) for i in range(adapter_mod.MAX_STEPS + 1)] + [REVIEW]
    site = FakeSite(steps=many)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and str(adapter_mod.MAX_STEPS) in r.reason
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


# --- Fix round 1 ---

async def test_failure_after_submit_click_reports_submitted(make):
    store_password()
    site = FakeSite()

    async def submit_then_break():
        site.actions.append(("submit", "Review"))
        raise RuntimeError("target closed")
    site.click_submit = submit_then_break
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Submitted but no confirmation seen"
    assert r.screenshot == b"png"


async def test_deadline_after_submit_reports_submitted(make, monkeypatch):
    store_password()
    monkeypatch.setattr(adapter_mod, "APPLY_DEADLINE_SECONDS", 0.5)
    monkeypatch.setattr(adapter_mod, "SUBMIT_MARGIN_S", 0)
    site = FakeSite()

    async def submit_and_hang():
        site.actions.append(("submit", "Review"))
        await asyncio.sleep(10)
    site.click_submit = submit_and_hang
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Submitted but no confirmation seen"


async def test_too_little_time_left_never_submits(make, monkeypatch):
    store_password()
    monkeypatch.setattr(adapter_mod, "APPLY_DEADLINE_SECONDS", 5)
    monkeypatch.setattr(adapter_mod, "SUCCESS_TIMEOUT_S", 30)
    site = FakeSite()
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Not submitted: ran out of time on the Review step"
    assert "submit" not in names(site)


async def test_applied_marker_with_enabled_apply_button_still_applies(make):
    site = FakeSite(applied=True, applied_button=True)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied" and r.reason == ""  # went through the flow, not "Already applied"
    assert "apply" in names(site) and "submit" in names(site)


async def test_submit_wording_on_non_review_step_is_never_clicked(make):
    store_password()
    site = FakeSite(next_text={"My Experience": " Submit  Application "})
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "not the Review step" in r.reason
    assert ("next", "My Experience") not in site.actions and "submit" not in names(site)


async def test_sign_in_verify_searches_since_click_then_lookback(make):
    store_password()
    site = FakeSite(auth="sign_in")
    site.sign_in_ok = False

    async def sign_in_asks_verify(email, password):
        site.actions.append(("sign_in", email))
        site.screen = "verify"
    site.sign_in = sign_in_asks_verify
    link = "https://expedia.wd108.myworkdayjobs.com/search/activate?token=abc"
    ad = make(site, links=[None, link])
    r = await ad.apply(job(), full_bank())
    assert [c[1] for c in ad.link_calls[:2]] == [NOW, NOW - adapter_mod.VERIFY_LOOKBACK]
    assert ad.link_calls[1][2] == 0  # the look-back is one search, not a second wait
    assert ("goto", link) in site.actions
    assert r.outcome == "failed" and "verify" in r.reason.lower()  # the second sign-in asks again


async def test_verification_landing_error_fails(make):
    site = FakeSite(after_create="verify", landing_error="This link has expired.")
    r = await make(site, link="https://expedia.wd108.myworkdayjobs.com/activate?t=1").apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"Verification link didn't work for {COMPANY}"
    assert accounts.has_password(TENANT)


async def test_verification_landing_on_other_host_fails(make):
    site = FakeSite(after_create="verify")
    r = await make(site, link="https://other.wd1.myworkdayjobs.com/activate?t=1").apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"Verification link didn't work for {COMPANY}"


async def test_verify_text_unchanged_by_the_click_is_not_a_verify_request(make):
    site = FakeSite(verify_on_form=True, after_create="create_account")
    ad = make(site, link="https://expedia.wd108.myworkdayjobs.com/activate?t=1")
    r = await ad.apply(job(), full_bank())
    assert ad.link_calls == []
    assert r.outcome == "failed" and r.reason == f"Workday account creation did not finish for {COMPANY}"


async def test_create_error_deletes_the_new_password(make):
    site = FakeSite(create_error="Password must contain a special character.")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "Password must contain a special character." in r.reason
    assert not accounts.has_password(TENANT)


async def test_account_already_exists_keeps_nothing_and_hides_email(make):
    site = FakeSite(create_error="An account with owner@example.com already exists.")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed"
    assert r.reason == f"An account for the owner's email already exists on {COMPANY} \u2014 save a new password under Profile › Workday companies"
    assert "owner@example.com" not in r.reason and "example.com" not in r.reason
    assert not accounts.has_password(TENANT)


async def test_draft_with_a_different_resume_fails(make):
    store_password()
    site = FakeSite(upload_name="Old_CV.docx")
    site.uploaded = True
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Workday has a different resume attached \u2014 remove it and retry"
    assert r.screenshot == b"png" and "upload" not in names(site) and "next" not in names(site)


async def test_draft_with_this_resume_skips_upload(make, resume):
    store_password()
    site = FakeSite(upload_name=resume.name)
    site.uploaded = True
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied" and "upload" not in names(site)


def test_timing_fits_the_queue_budget():
    from jobapp.apply_queue import APPLY_TIMEOUT_SECONDS
    assert adapter_mod.APPLY_DEADLINE_SECONDS == 270
    assert adapter_mod.SCREENSHOT_BUDGET_S == 5 and adapter_mod.CLOSE_BUDGET_S == 5
    assert adapter_mod.HTML_BUDGET_S == 5
    assert (adapter_mod.APPLY_DEADLINE_SECONDS + adapter_mod.SCREENSHOT_BUDGET_S + adapter_mod.HTML_BUDGET_S
            + adapter_mod.CLOSE_BUDGET_S) < APPLY_TIMEOUT_SECONDS


async def test_opening_the_page_counts_against_the_deadline(settings_factory, resume, fake_keyring, monkeypatch):
    monkeypatch.setattr(adapter_mod, "APPLY_DEADLINE_SECONDS", 0.1)

    async def open_never():
        await asyncio.sleep(10)
    ad = WorkdayAdapter(None, None, settings=settings_factory(resume_path=resume), apply_delay=no_sleep,
                        apply_page=open_never)
    r = await asyncio.wait_for(ad.apply(job(), full_bank()), 2)
    assert r.outcome == "failed" and r.reason == "Apply took longer than 0.1 s"


async def test_gmail_wait_shortened_to_fit_the_deadline(make, monkeypatch):
    monkeypatch.setattr(adapter_mod, "APPLY_DEADLINE_SECONDS", 20)
    site = FakeSite(after_create="verify")
    ad = make(site, link=None)
    r = await ad.apply(job(), full_bank())
    assert r.reason == f"Verify your email for {COMPANY}: no Workday email within 3 min"
    assert 0 <= ad.link_calls[0][2] <= 5


async def test_inner_timeout_is_not_reported_as_the_deadline(make):
    site = FakeSite()

    async def inner():
        raise TimeoutError("inner wait")
    site.click_apply = inner
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "took longer" not in r.reason and "inner wait" in r.reason


async def test_job_page_that_never_loaded(make):
    site = FakeSite(loaded=False)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Job page didn't load"
    assert "apply" not in names(site)


async def test_naukri_external_url_ending_in_apply(make):
    site = FakeSite()
    handoff = job(portal="naukri", portal_job_id="041226011455", url="https://www.naukri.com/x",
                  external_url=JOB_URL + "/apply")
    r = await make(site).apply(handoff, full_bank())
    assert r.outcome == "applied" and site.actions[0] == ("goto", JOB_URL)


async def test_url_without_requisition_skips_the_check(make):
    bare = "https://expedia.wd108.myworkdayjobs.com/en-US/search/job/India---Bangalore/Data-Scientist"
    site = FakeSite(requisition="R-111579", job_urls=(bare,))
    handoff = job(portal="naukri", portal_job_id="041226011455", url="https://www.naukri.com/x", external_url=bare)
    r = await make(site).apply(handoff, full_bank())
    assert r.outcome == "applied"


# --- Round 2: the sign-in chooser (Haleon) ---

async def test_chooser_with_password_signs_in_by_email(make):
    store_password()
    site = FakeSite(chooser=True)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    assert names(site)[:5] == ["goto", "apply", "autofill", "choose_email", "sign_in"]
    assert "create" not in names(site) and "show_sign_in" not in names(site)
    assert site.typed_passwords == [PASSWORD]


async def test_chooser_without_password_creates_account_by_email(make):
    site = FakeSite(chooser=True)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    assert names(site)[:6] == ["goto", "apply", "autofill", "choose_email", "show_create_account", "tick_consent"]
    assert ("create", "owner@example.com") in site.actions and "sign_in" not in names(site)


async def test_refused_sign_in_opens_an_unused_sign_up_mail_then_signs_in_again(make):
    """An account made while Gmail was disconnected was never verified: Workday calls that a wrong
    password. A sign-up mail from the last week verifies it, and the job is opened again."""
    store_password()
    site = FakeSite(auth="sign_in", sign_in_ok=False)
    link = "https://expedia.wd108.myworkdayjobs.com/search/activate?token=abc"
    ad = make(site, links=[link])

    real_goto = site.goto

    async def goto(url):
        if url == link:
            site.sign_in_ok = True  # verified: the next sign-in works
        await real_goto(url)
    site.goto = goto
    r = await ad.apply(job(), full_bank())
    assert ad.link_calls[0][1:] == (NOW - adapter_mod.SIGNUP_LOOKBACK, 0)  # one search, no wait
    assert ("goto", link) in site.actions and "create" not in names(site)
    assert r.outcome == "applied", r.reason


async def test_chooser_sign_in_error_never_creates(make):
    store_password()
    site = FakeSite(chooser=True, sign_in_ok=False)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"Workday sign-in failed for {COMPANY}: Wrong email address or password."
    assert "create" not in names(site) and "show_create_account" not in names(site)


# --- Round 3: DOM on failure, field names, unread steps ---

async def test_failure_keeps_page_html_without_the_password(make):
    store_password()
    site = FakeSite(auth="sign_in", sign_in_ok=False)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.page_html and "sign_in_error" in r.page_html
    assert PASSWORD not in r.page_html


async def test_needs_answer_keeps_page_html_applied_does_not(make):
    store_password()
    site = FakeSite()
    r = await make(site).apply(job(), AnswerBank([HEAR]))
    assert r.outcome == "needs_answer" and r.page_html and PASSWORD not in r.page_html
    site = FakeSite()
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied" and r.page_html is None


async def test_required_errors_are_listed_by_field_name(make):
    store_password()
    errors = ("Error: The field How Did You Hear About Us? is required and must have a value. "
              "Error: The field Postal Code is required and must have a value. "
              "Error: The field Postal Code is required and must have a value.")
    site = FakeSite(stuck_at="My Information", field_error=errors)
    r = await make(site).apply(job(), full_bank())
    # One of them is on the step: filled once more, then asked. The other is still named.
    assert r.outcome == "needs_answer" and r.reason == "Workday still asks for: How Did You Hear About Us?, Postal Code"
    assert [q.text for q in r.questions] == ["How did you hear about us"]


async def test_step_with_controls_but_no_fields_read_is_not_continued(make):
    store_password()
    site = FakeSite(steps=[MY_INFO, REVIEW], unread_controls_at="My Information")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Could not read the fields on 'My Information'; not continued"
    assert ("next", "My Information") not in site.actions and r.page_html


async def test_tenant_reaches_the_step_engine(make):
    store_password()
    site = FakeSite()
    await make(site).apply(job(), full_bank())
    assert site.fill_tenant == TENANT


async def test_resume_path_reaches_the_step_engine(make, resume):
    # Round 9: a step's empty Resume/CV field takes the configured resume.
    store_password()
    site = FakeSite()
    await make(site).apply(job(), full_bank())
    assert site.fill_resume == str(resume)


# --- Round 4 (live Haleon): wait for a step's fields to render before reading it ---

async def test_waits_for_fields_to_render_before_reading_and_filling(make):
    store_password()
    site = FakeSite(fields_after={"My Information": 5})
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    i_read = site.actions.index(("read", "My Information", COMPANY))
    assert site.reads_before_fields["My Information"] == 5  # all five empty reads happened first
    assert ("choose", "source--source", "Company Career Site") in site.actions[i_read:]
    assert site.actions.index(("next", "My Information")) > i_read


async def test_step_whose_fields_never_render_fails_without_next(make):
    store_password()
    site = FakeSite(fields_never_at="My Information")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"{COMPANY}: the My Information step showed no fields"
    assert ("next", "My Information") not in site.actions and ("read", "My Information", COMPANY) not in site.actions
    assert r.screenshot and r.page_html


# --- Round 5 (live Haleon): a prompt that chooses its single search hit by itself ---

PROMPT_SOURCE = FieldView("source--source", "How Did You Hear About Us?", "choice", (), True, "")
HALEON_INFO = ("applyFlowMyInfoPage", StepView("My Information", (PROMPT_SOURCE, JOB_TITLE), False))


async def test_prompt_auto_choice_matching_rule_b_is_kept_and_the_flow_continues(make):
    store_password()
    site = FakeSite(steps=[HALEON_INFO, REVIEW], auto_pick={"Career Site": "Haleon Careers Site"})
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    assert ("auto", "source--source", "Haleon Careers Site") in site.actions
    assert not [a for a in site.actions if a[0] in ("unpick", "pick")]
    assert ("next", "My Information") in site.actions


async def test_prompt_wrong_auto_choice_is_undone_and_asked_without_next(make):
    store_password()
    site = FakeSite(steps=[HALEON_INFO, REVIEW], auto_pick={s: "Agency Referral" for s in (
        "Career Site", "Careers", "Company Website", "Advert", "Job Board", "Job Portal", "Job Site", "Naukri",
        "LinkedIn")})
    bank = AnswerBank([WORKED_A, CONSENT_A])  # no saved source answer
    r = await make(site).apply(job(), bank)
    assert r.outcome == "needs_answer" and [q.text for q in r.questions] == ["How did you hear about us"]
    assert ("unpick", "source--source", "Agency Referral") in site.actions
    assert ("next", "My Information") not in site.actions


# --- Round 6 (live Cisco): resume a saved draft via "Continue Application" ---

def reads(site):
    return [a[1] for a in site.actions if a[0] == "read"]


async def test_draft_with_live_session_lands_on_my_information(make):
    store_password()
    site = FakeSite(draft_at="My Information")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    assert ("apply",) in site.actions and "autofill" not in names(site) and "upload" not in names(site)
    assert "sign_in" not in names(site) and "create" not in names(site)
    assert reads(site) == ["My Information", "My Experience", "Application Questions", "Review"]


async def test_draft_asks_to_sign_in_then_lands_on_application_questions(make):
    store_password()
    site = FakeSite(draft_at="Application Questions", draft_session=False, auth="sign_in")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    assert ("sign_in", "owner@example.com") in site.actions and "create" not in names(site)
    assert "upload" not in names(site) and reads(site) == ["Application Questions", "Review"]


async def test_draft_on_autofill_with_its_resume_attached_is_not_uploaded_again(make, resume):
    store_password()
    site = FakeSite(draft_at="Autofill with Resume", upload_name=resume.name)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason and "upload" not in names(site)
    assert "upload" not in names(site)


async def test_draft_on_autofill_with_another_resume_fails(make):
    store_password()
    site = FakeSite(draft_at="Autofill with Resume", upload_name="old-cv.pdf")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "different resume" in r.reason


async def test_resume_dialog_continues_the_draft(make):
    store_password()
    site = FakeSite(draft_at="My Information", resume_dialog=True)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    assert ("continue_draft",) in site.actions and reads(site)[0] == "My Information"


async def test_applied_page_without_controls_is_still_applied(make):
    site = FakeSite(applied=True, draft_at=None)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied" and r.reason == "Already applied on Workday" and "apply" not in names(site)


# --- Round 7 (review of round 6) ---

async def test_draft_dialog_without_draft_wording_fails_with_its_text(make):
    store_password()
    site = FakeSite(draft_at="My Information", resume_dialog=True, dialog_draft=False,
                    dialog_text="Please review our updated privacy terms. Continue")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "continue_draft" not in names(site)
    assert r.reason == (f"{COMPANY} showed a dialog: 'Please review our updated privacy terms. Continue'"
                        " \u2014 not continued")
    assert r.screenshot and r.page_html


async def test_dialog_after_plain_apply_is_never_continued(make):
    store_password()
    site = FakeSite(resume_dialog=True, dialog_draft=True)  # the job page showed Apply, not a draft
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "continue_draft" not in names(site) and "showed a dialog" in r.reason


@pytest.mark.parametrize("at", ["My Experience", "Application Questions"])
async def test_resumed_draft_with_another_resume_on_a_later_step_fails(make, at):
    store_password()
    site = FakeSite(draft_at="My Information", files_at={at: ("Old_CV.docx",)})
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "Workday has a different resume attached \u2014 remove it and retry"
    assert ("read", at, COMPANY) not in site.actions and "submit" not in names(site)


async def test_review_with_another_resume_is_not_submitted(make):
    store_password()
    site = FakeSite(draft_at="My Information", files_at={"Review": ("Old_CV.docx",)})
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "different resume" in r.reason and "submit" not in names(site)


async def test_review_with_our_resume_or_none_is_submitted(make, resume, caplog):
    import logging
    caplog.set_level(logging.INFO)
    store_password()
    site = FakeSite(draft_at="My Information", files_at={"Review": (resume.name,), "My Experience": (resume.name,)})
    assert (await make(site).apply(job(), full_bank())).outcome == "applied"
    site = FakeSite(draft_at="My Information")
    assert (await make(site).apply(job(), full_bank())).outcome == "applied"
    assert "no resume name on Review" in caplog.text


async def test_page_titled_review_without_the_review_container_is_not_submitted(make):
    store_password()
    site = FakeSite(steps=[("applyFlowOddPage", StepView("Review", (), False)), REVIEW])
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and "showed no fields" in r.reason and "submit" not in names(site)


@pytest.mark.parametrize("kw", [{"loading_at": "My Information"}, {"churn_at": "My Information"}])
async def test_step_still_loading_at_the_deadline_fails(make, kw):
    store_password()
    site = FakeSite(**kw)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"{COMPANY}: the My Information step did not finish loading"
    assert ("next", "My Information") not in site.actions and ("read", "My Information", COMPANY) not in site.actions


# --- Round 11: ticking "I currently work here" changes the step: read it again before Next ---

async def test_step_is_read_again_after_a_tick_that_changes_it(make):
    store_password()
    site = FakeSite(reread_at="My Information")
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "applied", r.reason
    mine = [a for a in site.actions if a[0] in ("read", "fill", "next") and a[1] == "My Information"]
    assert mine == [("read", "My Information", COMPANY), ("fill", "My Information"),
                    ("read", "My Information", COMPANY), ("fill", "My Information"), ("next", "My Information")]


async def test_a_step_that_keeps_asking_for_a_reread_is_not_continued(make):
    store_password()
    site = FakeSite(reread_at="My Information")
    site_fill = site.fill_step

    async def always(step, *a, **kw):
        site.reread_at = step.title if step.title == "My Information" else None
        return await site_fill(step, *a, **kw)
    site.fill_step = always
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == "The My Information step kept changing after it was filled"
    assert ("next", "My Information") not in site.actions


# --- Take over ---


class _Takeover:
    page_closed = False

    def __init__(self, outcome):
        self.outcome, self.handed, self.watched = outcome, 0, []

    def watch(self, tm):
        self.watched.append(tm)

    def after_handover(self, fn):
        pass

    async def hand_over(self, page):
        if self.handed:
            return "guard"
        self.handed += 1
        return self.outcome


async def test_takeover_cancel_returns_the_question_and_done_resumes_once_then_stops(make):
    store_password()
    for outcome in ("cancel", "done"):
        site = FakeSite()
        site.raw = object()  # the live Playwright page (a fake here)
        tk = _Takeover(outcome)
        r = await make(site).apply(job(), AnswerBank([HEAR]), takeover=tk)
        # still unanswered after the owner's turn: back to the owner, no second hand-over (loop guard)
        assert r.outcome == "needs_answer" and [q.text for q in r.questions] == [WORKED]
        assert tk.handed == 1 and tk.watched
        assert "submit" not in names(site)


async def test_workday_uploads_the_resume_for_path(make, engine, resume, tmp_path):
    from sqlalchemy.orm import Session

    from jobapp.models import ResumeVersion

    tailored = tmp_path / "v2.pdf"
    tailored.write_bytes(b"%PDF tailored for job 7")
    with Session(engine) as s:
        s.add(ResumeVersion(number=2, job_id=7, pdf_path=str(tailored)))
        s.commit()
    site = FakeSite()
    ad = make(site)
    ad._session_factory = lambda: Session(engine)
    store_password()
    await ad.apply(job(), full_bank())
    uploads = [a[1] for a in site.actions if a[0] == "upload"]
    assert uploads and all(u == b"%PDF tailored for job 7" for u in uploads)


# --- B2: a field Save and Continue calls required, though it looked optional ---

US_Q = FieldView("primaryQuestionnaire--q9", "Are you located in US?", "choice", ("Yes", "No"), False, "")
US_ERROR = "Error: The field Are you located in US? is required and must have a value."


class MissedSite(FakeSite):
    """My Information carries an optional-looking question; Next refuses until it has been chosen."""

    def __init__(self, **kw):
        info = ("applyFlowMyInfoPage", StepView("My Information", (SOURCE, US_Q), False))
        super().__init__(steps=[info, MY_EXP, QUESTIONS, REVIEW], stuck_at="My Information",
                         field_error=US_ERROR, **kw)

    async def click_next(self):
        if self.stuck_at and ("choose", US_Q.automation_id, "No") in self.actions:
            self.stuck_at = None
        await super().click_next()


async def test_missed_required_field_is_asked_not_failed(make):
    store_password()
    site = MissedSite()
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "needs_answer"
    assert [q.text for q in r.questions] == ["Are you located in US?"]
    assert r.questions[0].options == ("Yes", "No")


async def test_missed_required_field_is_filled_from_the_bank(make):
    store_password()
    site = MissedSite()
    us = AnswerEntry(id=9, label="Are you located in US?", answer="No", aliases=[], kind="choice")
    r = await make(site).apply(job(), full_bank(us))
    assert r.outcome == "applied"
    assert ("choose", US_Q.automation_id, "No") in site.actions
    assert sum(1 for a in site.actions if a == ("next", "My Information")) == 2


FOLLOW_UP = replace(US_Q, required=True)  # live Walmart 2026-12-23: shown only after another answer, already required


class FollowUpSite(MissedSite):
    """The required question appears once "How did you hear about us" is answered."""

    async def read_step(self, company):
        step = await super().read_step(company)
        if step.title != "My Information":
            return step
        shown = any(a[:2] == ("choose", SOURCE.automation_id) for a in self.actions)
        source = replace(SOURCE, value="Company Career Site") if shown else SOURCE
        return replace(step, fields=(source, FOLLOW_UP) if shown else (source,))


async def test_a_question_that_appears_after_another_answer_is_answered_or_asked(make):
    store_password()
    us = AnswerEntry(id=9, label="Are you located in US?", answer="No", aliases=[], kind="choice")
    assert (await make(FollowUpSite()).apply(job(), full_bank(us))).outcome == "applied"
    r = await make(FollowUpSite()).apply(job(), full_bank())
    assert r.outcome == "needs_answer" and [q.text for q in r.questions] == ["Are you located in US?"]


# --- Workday's own reading of the resume, refused by Workday ---

TITLE_F = FieldView("workExperience-1--jobTitle", "Job Title", "text", (), True, "Enginer ???")
COMPANY_F = FieldView("workExperience-1--companyName", "Company", "text", (), True, "Acme")
WORK = History(work=(Work("Engineer", "Acme", start="2021-07"),))


class RefusedSite(FakeSite):
    """Save and Continue refuses the job title until `good` has been typed `times` times."""

    def __init__(self, good="Engineer", fields=(TITLE_F, COMPANY_F)):
        self.good = good
        exp = ("applyFlowMyExpPage", StepView("My Experience", fields, False))
        super().__init__(steps=[MY_INFO, exp, QUESTIONS, REVIEW], stuck_at="My Experience",
                         field_error="Error - Job Title This value has invalid characters.")

    async def state(self):
        st = await super().state()
        return replace(st, errors=(("Job Title", "This value has invalid characters."),)) if st.field_errors else st

    async def click_next(self):
        if self.stuck_at and self._step()[1].title == self.stuck_at and ("type", TITLE_F.automation_id, self.good) in self.actions:
            self.stuck_at = None
        await super().click_next()


async def test_a_confirmed_topic_answers_a_reworded_question(make):
    store_password()
    site = FakeSite()
    bank = AnswerBank([HEAR, CONSENT_A], History(work=(Work("Engineer", "Acme"),)), Topics({"worked_here": "No"}, COMPANY))
    r = await make(site).apply(job(), bank)
    assert r.outcome == "applied" and ("choose", WORKED_Q.automation_id, "No") in site.actions
    r = await make(FakeSite()).apply(job(), AnswerBank([HEAR, CONSENT_A], None, Topics({}, COMPANY)))
    assert r.outcome == "needs_answer" and [q.text for q in r.questions] == [WORKED]


async def test_a_wrong_title_is_corrected_from_the_saved_job_before_continuing(make):
    store_password()
    site = RefusedSite()
    r = await make(site).apply(job(), AnswerBank([HEAR, WORKED_A, CONSENT_A], WORK))
    assert r.outcome == "applied" and sum(a == ("next", "My Experience") for a in site.actions) == 1


async def test_a_value_workday_refuses_twice_is_asked_alone_with_its_message(make):
    store_password()
    site = RefusedSite(good="Software Engineer")
    r = await make(site).apply(job(), AnswerBank([HEAR, WORKED_A, CONSENT_A], WORK))
    assert r.outcome == "needs_answer" and len(r.questions) == 1
    assert r.questions[0].text == "Work Experience — Job Title for Engineer, Acme (2021-07)"
    assert r.reason == "Workday did not accept 'Job Title': This value has invalid characters."
    assert sum(a == ("type", TITLE_F.automation_id, "Engineer") for a in site.actions) == 2  # corrected, then once more
    answer = AnswerEntry(id=9, label=r.questions[0].text, answer="Software Engineer", aliases=[], kind="text")
    r = await make(RefusedSite(good="Software Engineer")).apply(job(), AnswerBank([HEAR, WORKED_A, CONSENT_A, answer], WORK))
    assert r.outcome == "applied"


async def test_a_refused_value_without_saved_work_uses_the_answer_bank_or_asks(make):
    store_password()
    r = await make(RefusedSite()).apply(job(), full_bank())
    assert r.outcome == "needs_answer" and [q.text for q in r.questions] == ["Work Experience — Job Title"]
    title = AnswerEntry(id=9, label="Work Experience — Job Title", answer="Engineer", aliases=[], kind="text")
    assert (await make(RefusedSite()).apply(job(), full_bank(title))).outcome == "applied"


async def test_a_refusal_that_names_no_field_on_the_step_fails_with_workdays_text(make):
    store_password()
    r = await make(RefusedSite(fields=(COMPANY_F,))).apply(job(), full_bank())
    assert r.outcome == "failed" and "invalid characters" in r.reason


async def test_missed_field_not_on_the_step_still_fails_with_its_name(make):
    store_password()
    site = FakeSite(stuck_at="My Information", field_error=US_ERROR)
    r = await make(site).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason == f"{COMPANY} needs: Are you located in US?"


# --- A: a job page that says the job is gone ---

async def test_closed_workday_job_is_skipped_not_failed(make):
    from jobapp.portals.closed import CLOSED_REASON

    class Gone(FakeSite):
        async def state(self):
            st = await super().state()
            return replace(st, apply_button=False, applied_marker=False) if self.screen == "job" else st

        async def says_closed(self):
            return True

    r = await make(Gone()).apply(job(), full_bank())
    assert r.outcome == "failed" and r.closed and r.reason == CLOSED_REASON


# --- A refused password is tried once, not once per job ---

def _with_db(ad, engine):
    from sqlalchemy.orm import Session
    ad._session_factory = lambda: Session(engine)
    return ad


def _state(engine):
    from sqlalchemy.orm import Session
    from jobapp import workday_accounts
    with Session(engine) as s:
        return workday_accounts.state(s, TENANT)


async def test_a_refused_password_is_not_tried_again_for_the_next_job(make, engine):
    store_password()
    first = FakeSite(auth="sign_in", sign_in_ok=False)
    r = await _with_db(make(first), engine).apply(job(), full_bank())
    assert "Wrong email address" in r.reason and _state(engine) == "refused"
    second = FakeSite(auth="sign_in", sign_in_ok=False)
    r = await _with_db(make(second), engine).apply(job(), full_bank())
    assert r.outcome == "failed" and r.reason.startswith(f"Workday sign-in failed for {COMPANY}")
    assert "Workday companies" in r.reason
    assert second.typed_passwords == [] and not getattr(second, "opened", False)


async def test_a_good_sign_in_is_noted(make, engine):
    store_password()
    r = await _with_db(make(FakeSite(auth="sign_in")), engine).apply(job(), full_bank())
    assert r.outcome == "applied" and _state(engine) == "ok"


async def test_an_unfinished_sign_up_is_unconfirmed_but_may_still_be_tried(make, engine):
    r = await _with_db(make(FakeSite(after_create="verify"), link=None), engine).apply(job(), full_bank())
    assert r.outcome == "failed" and _state(engine) == "unconfirmed"
    site = FakeSite(auth="sign_in")
    r = await _with_db(make(site), engine).apply(job(), full_bank())
    assert r.outcome == "applied" and _state(engine) == "ok"
