"""The page side of the Workday apply flow: one snapshot of what is on screen, plus named actions.

`PlaywrightApplyPage` is the only code that touches the browser for `WorkdayAdapter.apply`; the
flow's decisions live in the adapter (and the step engine in form.py), so tests can drive the flow
with a fake page. Selectors come from selectors.py (docs/workday-apply-notes.md); the ones marked
"unobserved" there are best guesses, so an unexpected page shows up as an unrecognised state, never
as a guess.

The account password is passed to `create_account` / `sign_in` only. It is typed and compared, never
logged, and never put in an exception message (`FlowError` messages are fixed text).
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
from dataclasses import dataclass, fields
from typing import Protocol
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError

from jobapp.answers import AnswerBank
from jobapp.portals.naukri.chatbot import ACTION_TIMEOUT_MS, TYPE_DELAY_MS, Delay
from jobapp.portals.workday import form
from jobapp.portals.workday import selectors as S
from jobapp.portals.workday.form import FillOutcome, StepView

log = logging.getLogger(__name__)

NAV_TIMEOUT_MS = 30_000
UPLOAD_TIMEOUT_MS = 15_000
SCREENSHOT_TIMEOUT_MS = 5_000
CLOSE_TIMEOUT_SECONDS = 5

# Text markers, JavaScript-compatible (used in the page) and case-insensitive.
# R24: unobserved; best-effort wording of an "already applied" job page. Matched only in the job
# header / Apply area (never sidebars, footers or the description), and only without an enabled Apply
# button: Candidate Home's "Jobs that you have applied for" (13) must never count.
ALREADY_APPLIED_RE = r"\byou(?:'|’| ha)ve applied\b|\balready applied\b"
# R22: unobserved; a "verify your email / account" message after sign-up or sign-in, matched only
# inside the sign-in content (a job page's fraud notice must not count). Not "Verify New Password"
# (the Create Account form's own label, 02_create_account.html).
VERIFY_RE = (r"\bverify (?:your )?(?:e-?mail|account)\b|\bverification (?:e-?mail|link)\b"
             r"|\bcheck your (?:e-?mail|inbox)\b|\bactivate your account\b|\bconfirm your (?:e-?mail|account)\b")
# R21: unobserved; a tenant application limit. Must not match the success modal's reminder "we limit
# applications to 5 within a 45-day window" (13_success_candidate_home.html).
LIMIT_RE = (r"\bmaximum (?:number of )?applications\b|\bapplication limit\b"
            r"|\b(?:reached|exceeded) (?:the|your) (?:maximum|limit)\b|\btoo many applications\b")
SUCCESS_RE = r"\bsubmitted\b"  # candidateHomeTaskModal h2 "Application Submitted" (§10)


class FlowError(Exception):
    """A page action that could not be done. The message is fixed text for the owner."""


@dataclass(frozen=True)
class PageState:
    url: str = ""
    captcha: bool = False
    applied_marker: bool = False
    apply_button: bool = False  # shown and enabled: Apply, or Continue Application on a saved draft
    draft: bool = False  # the job page's control is "Continue Application" (round 6, Cisco)
    resume_dialog: bool = False  # an (unobserved) "Continue / Start Over" dialog offers Continue
    dialog_text: str = ""  # that dialog's visible text (for the failure reason)
    dialog_draft: bool = False  # it reads as about a saved application (wording, or a Start Over button)
    file_names: tuple[str, ...] = ()  # attached file names the page shows (file-upload-item-name)
    requisition: str = ""
    popup: bool = False  # "Start Your Application"
    autofill_link: bool = False
    auth: str = ""  # "create_account" | "sign_in" | "chooser" (social buttons + "Sign in with email") | ""
    auth_error: str = ""  # error text on the sign-in / create-account form
    consent_label: str = ""  # Create Account privacy checkbox label
    consent_intro: str = ""  # the privacy notice above it
    verify: bool = False  # a "verify your email" message
    signed_in: bool = False
    container: str = ""  # the step's applyFlow<Name>Page automation id
    title: str = ""
    loading: bool = False
    next_text: str = ""
    next_enabled: bool = False
    upload_done: bool = False
    upload_name: str = ""  # the file Autofill with Resume holds
    uploading: bool = False  # round 10: an attached file is still uploading (loading dots)
    upload_error: str = ""  # round 10: an error shown on an attached file's item (unobserved)
    field_errors: str = ""  # error text outside the sign-in form
    errors: tuple[tuple[str, str], ...] = ()  # the Errors panel, item by item: (field label, message)
    invalid_ids: tuple[str, ...] = ()  # fkit ids of the fields the page marks invalid
    page_error: str = ""  # a tenant limit message (R21)
    success: bool = False
    control_count: int = 0  # shown form controls in the step container (a read_step sanity check)
    field_count: int = 0  # formField-* wrappers in the step container (round 4: render wait)


class ApplyPage(Protocol):
    async def goto(self, url: str) -> None: ...
    async def state(self) -> PageState: ...
    async def click_apply(self) -> None: ...
    async def continue_draft(self) -> None: ...
    async def choose_autofill(self) -> None: ...
    async def choose_email_sign_in(self) -> None: ...
    async def show_sign_in(self) -> None: ...
    async def show_create_account(self) -> None: ...
    async def tick_consent(self) -> None: ...
    async def create_account(self, email: str, password: str) -> None: ...
    async def sign_in(self, email: str, password: str) -> None: ...
    async def upload_resume(self, path: str) -> None: ...
    async def read_step(self, company: str) -> StepView: ...
    async def fill_step(self, step: StepView, bank: AnswerBank, delay: Delay, company: str,
                        tenant: str = "", resume: str | None = None) -> FillOutcome: ...
    async def click_next(self) -> None: ...
    async def click_submit(self) -> None: ...
    async def screenshot(self) -> bytes | None: ...
    async def page_html(self) -> str | None: ...
    async def close(self) -> None: ...


_STATE_JS = r"""
(s) => {
  const shown = (e) => {
    if (!e || e.closest('[hidden]')) return false;
    const st = getComputedStyle(e);
    return st.display !== 'none' && st.visibility !== 'hidden' && e.getClientRects().length > 0;
  };
  const all = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const first = (sel, root) => all(sel, root).find(shown) || null;
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const text = (e) => e ? clean(e.innerText || e.textContent) : '';
  const re = (src) => new RegExp(src, 'i');
  // Visible page text without the job description (free text that may say anything).
  const parts = [];
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const p = n.parentElement;
    if (!p || p.closest(s.description) || p.closest('script,style,noscript') || !shown(p)) continue;
    parts.push(n.nodeValue);
  }
  const pageText = clean(parts.join(' '));
  const out = {url: location.href};
  out.captcha = !!first(s.captcha);
  const startButton = first(s.applyButton);
  const continueButton = startButton ? null : first(s.continueApplication);
  const applyButton = startButton || continueButton;
  out.draft = !!continueButton;
  const resumeDialog = all(s.dialog).filter(shown).find(d => !d.querySelector(s.autofill)
    && all(s.dialogAction, d).some(b => shown(b) && re(s.resumeContinueRe).test(text(b))));
  out.resume_dialog = !!resumeDialog;
  out.dialog_text = resumeDialog ? text(resumeDialog).slice(0, 300) : '';
  out.dialog_draft = !!resumeDialog && (re(s.resumeDialogTextRe).test(text(resumeDialog))
    || all(s.dialogAction, resumeDialog).some(b => shown(b) && re(s.startOverRe).test(text(b))));
  out.file_names = all(s.fileName).filter(shown).map(text).filter(Boolean);
  out.apply_button = !!applyButton && !applyButton.disabled && applyButton.getAttribute('aria-disabled') !== 'true';
  // The job header's own block: the title and the Apply area under it (01), nothing else.
  const header = document.querySelector(s.jobHeader);
  const region = header && header.parentElement;
  let regionText = '';
  if (region) {
    const w = document.createTreeWalker(region, NodeFilter.SHOW_TEXT);
    const bits = [];
    while ((n = w.nextNode())) {
      const p = n.parentElement;
      if (p && !p.closest(s.jobHeader) && shown(p)) bits.push(n.nodeValue);
    }
    regionText = clean(bits.join(' '));
  }
  out.applied_marker = !out.apply_button && re(s.appliedRe).test(regionText);
  out.requisition = text(document.querySelector(s.requisition));
  const popup = first(s.popup);
  out.popup = !!popup;
  out.autofill_link = !!first(s.autofill, popup || document);
  const auth = first(s.signIn);
  out.auth = ''; out.auth_error = ''; out.consent_label = ''; out.consent_intro = '';
  if (auth) {
    if (first(s.email, auth) && first(s.password, auth)) {
      out.auth = first(s.verifyPassword, auth) ? 'create_account' : 'sign_in';
    } else if (first(s.emailChoice, auth)) {
      out.auth = 'chooser';
    }
    out.auth_error = [...new Set(all(s.errors, auth).filter(shown).map(text).filter(Boolean))].join(' ');
    const box = auth.querySelector(s.consentBox);
    if (box) {
      const lab = box.id ? document.querySelector('label[for="' + CSS.escape(box.id) + '"]') : null;
      out.consent_label = text(lab) || clean(box.getAttribute('aria-label'));
      out.consent_intro = clean(all(s.richText, auth).filter(e => !e.closest(s.passwordRules))
                                  .map(e => e.textContent).join(' '));
    }
  }
  out.verify = !!auth && re(s.verifyRe).test(text(auth));
  out.signed_in = !!document.querySelector(s.signedIn);
  const containers = all(s.containers).filter(e => !s.notContainers.includes(e.getAttribute('data-automation-id')));
  const c = containers.find(shown) || containers[0];
  out.container = c ? c.getAttribute('data-automation-id') : '';
  out.field_count = c ? all(s.formField, c).length : 0;
  out.control_count = c ? all(s.controls, c).filter(e => shown(e) && !e.closest(s.honeypot)).length : 0;
  out.title = text(document.querySelector(s.title));
  out.loading = !!document.querySelector(s.loading);
  const next = first(s.next);
  out.next_text = text(next);
  out.next_enabled = !!next && !next.disabled && next.getAttribute('aria-disabled') !== 'true';
  out.upload_done = !!first(s.uploadDone);
  out.upload_name = text(document.querySelector(s.uploadName));
  const items = all(s.fileItem).filter(i => !i.closest('[hidden]'));
  out.uploading = items.some(i => !!i.querySelector(s.loadingDots)
    || all(s.liveMessage, i).some(m => re(s.loadingRe).test(text(m))));
  out.upload_error = items.flatMap(i => all(s.itemError, i)).map(text).filter(Boolean).join(' ');
  const errs = all(s.errors).filter(e => shown(e) && !(auth && auth.contains(e))).map(text).filter(Boolean);
  const invalid = all(s.invalid).filter(e => shown(e) && !(auth && auth.contains(e))).map(e => {
    const lab = e.id ? document.querySelector('label[for="' + CSS.escape(e.id) + '"]') : null;
    return lab ? 'Check the field ' + text(lab).replace(/\*$/, '') : '';
  }).filter(Boolean);
  out.field_errors = [...new Set([...errs, ...invalid])].join(' ');
  // The panel's items (live Walmart 2026-12-23): <li><button aria-describedby=H>Error - <label></button><div id=H>.
  out.errors = all(s.errorItems).filter(shown).map(b => {
    const hint = document.getElementById(b.getAttribute('aria-describedby') || '');
    return [text(b).replace(/^Error\s*[-–]?\s*/i, ''), text(hint)];
  }).filter(e => e[0]);
  out.invalid_ids = [...new Set(all(s.invalid).map(e => e.closest('[' + s.fkit + ']')).filter(Boolean)
    .map(w => w.getAttribute(s.fkit)))];
  const messages = all(s.messages + ', ' + s.errors).filter(shown).map(text);
  out.page_error = messages.find(t => re(s.limitRe).test(t)) || '';
  const heading = first(s.successHeading);
  out.success = !!heading && re(s.successRe).test(text(heading));
  return out;
}
"""
_STATE_ARGS = {
    "description": S.JOB_DESCRIPTION, "jobHeader": S.JOB_HEADER, "uploadName": S.UPLOAD_NAME, "captcha": S.CAPTCHA,
    "appliedRe": ALREADY_APPLIED_RE, "verifyRe": VERIFY_RE, "limitRe": LIMIT_RE, "successRe": SUCCESS_RE,
    "applyButton": S.APPLY_BUTTON, "requisition": S.REQUISITION_ID, "popup": S.START_POPUP,
    "continueApplication": S.CONTINUE_APPLICATION_BUTTON, "dialog": S.DIALOG, "dialogAction": S.DIALOG_ACTION,
    "resumeContinueRe": S.RESUME_CONTINUE_RE, "resumeDialogTextRe": S.RESUME_DIALOG_TEXT_RE,
    "startOverRe": S.START_OVER_RE, "fileName": S.FILE_NAME, "fileItem": S.FILE_UPLOAD_ITEM,
    "loadingDots": S.FILE_LOADING_DOTS, "liveMessage": S.FILE_LIVE_MESSAGE, "loadingRe": S.FILE_LOADING_RE,
    "itemError": S.FILE_ITEM_ERROR,
    "autofill": S.AUTOFILL_LINK, "signIn": S.SIGN_IN_CONTENT, "email": S.AUTH_EMAIL, "password": S.AUTH_PASSWORD,
    "verifyPassword": S.AUTH_VERIFY_PASSWORD, "emailChoice": S.EMAIL_SIGN_IN, "consentBox": S.CREATE_ACCOUNT_CHECKBOX, "richText": S.RICH_TEXT,
    "passwordRules": S.PASSWORD_RULES, "signedIn": S.SIGNED_IN_MENU, "containers": S.STEP_CONTAINER_ANY,
    "notContainers": list(S.NOT_STEP_CONTAINERS), "title": S.STEP_TITLE, "loading": S.LOADING_PAGE,
    "errorItems": S.ERROR_ITEM, "fkit": S.FKIT_ATTR, "controls": S.STEP_CONTROLS, "honeypot": S.HONEYPOT, "formField": S.FORM_FIELD,
    "next": S.NEXT_BUTTON, "uploadDone": S.UPLOAD_DONE, "errors": S.ERROR_TEXT, "invalid": S.INVALID_FIELD,
    "messages": S.MESSAGE_CONTAINERS, "successHeading": S.SUCCESS_MODAL_HEADING,
}
_STATE_FIELDS = {f.name for f in fields(PageState)}


def _first_line(e: Exception) -> str:
    return (str(e).splitlines() or [type(e).__name__])[0]


# Round 3: the DOM saved with a failure. Values are copied from the live inputs into the clone so the
# file shows what was filled; a password is never copied and its attribute is blanked.
_PAGE_HTML_JS = r"""() => {
  const live = [...document.querySelectorAll('input, textarea')];
  const root = document.documentElement.cloneNode(true);
  const copies = [...root.querySelectorAll('input, textarea')];
  copies.forEach((c, i) => {
    const l = live[i];
    const type = (c.getAttribute('type') || '').toLowerCase();
    if (type === 'password') { c.setAttribute('value', ''); return; }
    if (!l) return;
    if (type === 'checkbox' || type === 'radio') { if (l.checked) c.setAttribute('checked', ''); else c.removeAttribute('checked'); }
    else if (c.tagName === 'TEXTAREA') c.textContent = l.value;
    else if (type !== 'file') c.setAttribute('value', l.value);
  });
  root.querySelectorAll('script, noscript').forEach(e => e.remove());
  return '<!DOCTYPE html>\n' + root.outerHTML;
}"""


class PlaywrightApplyPage:
    def __init__(self, page) -> None:
        self._page = page
        self.finalized = False  # POST .../finalize answered 200 (notes §10)
        page.on("response", self._on_response)

    async def says_closed(self) -> bool:
        """The page says the job is gone (read only when it shows no Apply button)."""
        from jobapp.portals.closed import page_says_closed
        return await page_says_closed(self._page)

    @property
    def raw(self):
        """The Playwright page (Take over streams and drives it)."""
        return self._page

    def _on_response(self, response) -> None:
        try:
            if (response.request.method == "POST" and response.status == 200
                    and urlparse(response.url).path.endswith(S.FINALIZE_PATH_SUFFIX)):
                self.finalized = True
        except Exception:  # a listener must never raise into Playwright
            pass

    async def goto(self, url: str) -> None:
        try:
            await self._page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        except PlaywrightError as e:
            # The URL (e.g. a verification link's token) is left out of the reason.
            raise FlowError(f"Could not open the Workday page: {_first_line(e).split(' at ')[0]}") from None

    async def state(self) -> PageState:
        try:
            data = await self._page.evaluate(_STATE_JS, _STATE_ARGS)
        except PlaywrightError:  # mid-navigation: nothing to read yet
            return PageState(url=self._page.url, success=self.finalized)
        data = {k: v for k, v in data.items() if k in _STATE_FIELDS}
        data["success"] = bool(data.get("success")) or self.finalized
        data["file_names"] = tuple(data.get("file_names") or ())
        data["errors"] = tuple((e[0], e[1]) for e in data.get("errors") or ())
        data["invalid_ids"] = tuple(data.get("invalid_ids") or ())
        return PageState(**data)

    async def _click(self, selector: str, what: str, root: str = "") -> None:
        target = self._page.locator(f"{root} {selector}".strip() if root else selector).filter(visible=True).first
        try:
            await target.click(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError:
            raise FlowError(f"Could not click {what}") from None

    async def click_apply(self) -> None:
        """Apply, or Continue Application when the job has a saved draft (Apply wins when both show)."""
        if await self._page.locator(S.APPLY_BUTTON).filter(visible=True).count():
            await self._click(S.APPLY_BUTTON, "Apply")
        else:
            await self._click(S.CONTINUE_APPLICATION_BUTTON, "Continue Application")

    async def continue_draft(self) -> None:
        """The resume dialog's Continue (exact text); never Start Over or anything else."""
        actions = self._page.locator(S.DIALOG).filter(visible=True).locator(S.DIALOG_ACTION).filter(visible=True)
        try:
            # whole visible text, whitespace collapsed, against the exact pattern (never Start Over)
            i = await actions.evaluate_all(
                "(els, src) => els.findIndex(e => new RegExp(src, 'i').test("
                "(e.innerText || e.textContent || '').replace(/\\s+/g, ' ').trim()))", S.RESUME_CONTINUE_RE)
            if i < 0:
                raise FlowError("Could not click Continue on the saved-application dialog")
            await actions.nth(i).click(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError:
            raise FlowError("Could not click Continue on the saved-application dialog") from None

    async def choose_autofill(self) -> None:
        await self._click(S.AUTOFILL_LINK, "Autofill with Resume")

    async def choose_email_sign_in(self) -> None:
        # The chooser's only button this app clicks; never Apple / Google / LinkedIn (S.SOCIAL_SIGN_IN).
        await self._click(S.EMAIL_SIGN_IN, "Sign in with email", S.SIGN_IN_CONTENT)

    async def show_sign_in(self) -> None:
        await self._click(S.SIGN_IN_LINK, "Sign In")

    async def show_create_account(self) -> None:
        await self._click(S.CREATE_ACCOUNT_LINK, "Create Account")

    async def tick_consent(self) -> None:
        box = self._page.locator(f"{S.SIGN_IN_CONTENT} {S.CREATE_ACCOUNT_CHECKBOX}").first
        try:
            if not await box.is_checked(timeout=ACTION_TIMEOUT_MS):
                await box.click(timeout=ACTION_TIMEOUT_MS)
            ok = await box.evaluate("e => e.checked || e.getAttribute('aria-checked') === 'true'")
        except PlaywrightError:
            raise FlowError("Could not tick the Create Account privacy checkbox") from None
        if not ok:
            raise FlowError("The Create Account privacy checkbox did not stay ticked")

    async def _type(self, selector: str, value: str, what: str) -> None:
        """Type into a sign-in form box and check it holds exactly `value`. Errors never carry the value."""
        box = self._page.locator(f"{S.SIGN_IN_CONTENT} {selector}").filter(visible=True).first
        try:
            await box.click(timeout=ACTION_TIMEOUT_MS)
            await box.fill("", timeout=ACTION_TIMEOUT_MS)
            await box.press_sequentially(value, delay=random.randint(*TYPE_DELAY_MS),
                                         timeout=ACTION_TIMEOUT_MS + len(value) * TYPE_DELAY_MS[1])
            same = await box.evaluate("(e, v) => e.value === v", value)
        except PlaywrightError:
            raise FlowError(f"Could not type the {what}") from None
        if not same:
            raise FlowError(f"The {what} box did not take what was typed")

    async def create_account(self, email: str, password: str) -> None:
        # The beecatcher honeypot (§2) is never touched; only the named boxes are typed into.
        await self._type(S.AUTH_EMAIL, email, "email address")
        await self._type(S.AUTH_PASSWORD, password, "password")
        await self._type(S.AUTH_VERIFY_PASSWORD, password, "password confirmation")
        await self._click(S.CREATE_ACCOUNT_SUBMIT, "Create Account", S.SIGN_IN_CONTENT)

    async def sign_in(self, email: str, password: str) -> None:
        await self._type(S.AUTH_EMAIL, email, "email address")
        await self._type(S.AUTH_PASSWORD, password, "password")
        await self._click(S.SIGN_IN_SUBMIT, "Sign In", S.SIGN_IN_CONTENT)

    async def upload_resume(self, path: str) -> None:
        try:
            await self._page.locator(S.RESUME_FILE_INPUT).first.set_input_files(path, timeout=UPLOAD_TIMEOUT_MS)
        except PlaywrightError:
            raise FlowError("Could not attach the resume on Autofill with Resume") from None

    async def read_step(self, company: str) -> StepView:
        return await form.read_step(self._page, company=company)

    async def fill_step(self, step: StepView, bank: AnswerBank, delay: Delay, company: str,
                        tenant: str = "", resume: str | None = None) -> FillOutcome:
        return await form.fill_step(self._page, step, bank, delay, company=company, tenant=tenant, resume=resume)

    async def _next_button(self):
        button = self._page.locator(S.NEXT_BUTTON).filter(visible=True).first
        try:
            return button, (await button.inner_text(timeout=ACTION_TIMEOUT_MS)).strip()
        except PlaywrightError:
            raise FlowError("The Continue button is not on the page") from None

    async def click_next(self) -> None:
        button, text = await self._next_button()
        if is_submit_wording(text):  # R20: Submit is clicked by click_submit only
            raise FlowError("Refusing to click Submit outside the Review step")
        try:
            await button.click(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError:
            raise FlowError(f"Could not click {text or 'Continue'}") from None

    async def click_submit(self) -> None:
        button, text = await self._next_button()
        on_review = await self._page.locator(S.REVIEW_PAGE).count() > 0
        if not on_review or text.lower() != S.SUBMIT_TEXT.lower():  # R20, checked again on the page
            raise FlowError("Refusing to submit: the page is not the Review step")
        try:
            await button.click(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError:
            raise FlowError("Could not click Submit") from None

    async def screenshot(self) -> bytes | None:
        try:
            return await self._page.screenshot(timeout=SCREENSHOT_TIMEOUT_MS)
        except PlaywrightError:
            return None

    async def page_html(self) -> str | None:
        """The page's HTML for local debugging: scripts removed, every password value blanked, the
        current values of other inputs written into their value attributes. Bounded like the screenshot."""
        try:
            return await asyncio.wait_for(self._page.evaluate(_PAGE_HTML_JS), timeout=SCREENSHOT_TIMEOUT_MS / 1000)
        except (PlaywrightError, TimeoutError):
            return None

    async def close(self) -> None:
        try:
            self._page.remove_listener("response", self._on_response)
        except Exception:
            pass
        try:
            await asyncio.wait_for(self._page.close(), timeout=CLOSE_TIMEOUT_SECONDS)
        except (PlaywrightError, TimeoutError):
            pass


APPLY_SUFFIXES = frozenset({"apply", "autofillwithresume", "applymanually", "usemylastapplication"})


def is_submit_wording(text: str) -> bool:
    """The footer button would submit: any text containing "submit" (R20, whitespace/icon text tolerant)."""
    return "submit" in " ".join((text or "").split()).lower()


def job_page_url(url: str) -> str:
    """A Workday job URL without trailing apply-flow segments (.../<slug>/apply[/autofillWithResume])."""
    parts = urlparse(url or "")
    segs = parts.path.rstrip("/").split("/")
    while len(segs) > 1 and segs[-1].lower() in APPLY_SUFFIXES:
        segs.pop()
    return parts._replace(path="/".join(segs), query="", fragment="").geturl()


def requisition_of(url: str) -> str:
    """The id after the last '_' of a Workday job URL's last path segment (apply-flow segments
    skipped), lowercased ('' if none)."""
    last = urlparse(job_page_url(url)).path.rstrip("/").rsplit("/", 1)[-1]
    return last.rsplit("_", 1)[1].lower() if "_" in last else ""


def same_requisition(expected: set[str], found: str) -> bool:
    """The page's requisition id is the job's. The URL id carries a posting suffix the page's
    `requisitionId` does not ('R-111579-1' vs 'R-111579', notes §1)."""
    f = (found or "").strip().lower()
    if not f:
        return False
    for e in expected:
        if e == f or re.fullmatch(re.escape(f) + r"-\d+", e) or re.fullmatch(re.escape(e) + r"-\d+", f):
            return True
    return False
