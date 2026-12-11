"""LinkedIn Easy Apply as pure page logic: the apply dialog stepper, driven through a Playwright page.

Nothing here knows how the page was opened, so browser tests drive it over `set_content` fixtures.
LinkedIn's class names are obfuscated and change, so everything is found by role, aria-label, label
text and input type. A required question the answer bank cannot answer is returned as `needs_answer`
and the dialog is discarded; "Submit application" is clicked only on the review page, and the job
counts as applied only once LinkedIn shows its "sent" confirmation."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from jobapp.answers import AnswerBank, Question
from jobapp.portals.closed import CLOSED_REASON, page_says_closed
from jobapp.takeover import TakeoverSession, challenge_result, drive, submit_guard
from jobapp.portals.base import LINKEDIN_NEEDS_LOGIN_MESSAGE, SUBMIT_UNCONFIRMED, ApplyResult, PortalChallenge, PortalNeedsLogin

NEEDS_LOGIN_MESSAGE = LINKEDIN_NEEDS_LOGIN_MESSAGE
CHALLENGE_TEXT = re.compile(
    r"security verification|quick security check|unusual activity|captcha|checkpoint|"
    r"verify (that )?you.?re (a )?human|verify your identity", re.I)
CHALLENGE_FRAME = re.compile(r"captcha|checkpoint|challenge|arkose|recaptcha", re.I)
# Only the dialog, overlays and iframes are searched for a challenge, never the job description behind them.
OVERLAYS = 'dialog[open], [role="dialog"], [role="alertdialog"], [role="alert"]'
SENT_REGIONS = f'{OVERLAYS}, [data-testid*="toast" i]'
SENT_TEXT = re.compile(r"your application was sent|application (was )?submitted|application sent", re.I)
EASY_APPLY = 'button[aria-label^="Easy Apply"], a[aria-label^="Easy Apply"]'
EXTERNAL_APPLY = ('a[aria-label^="Apply"]:not([aria-label^="Easy Apply"]), '
                  'button[aria-label^="Apply"]:not([aria-label^="Easy Apply"])')
SIGNED_OUT = 'input[name="session_key"], form[action*="login-submit"]'
DIALOG = "dialog[open]"
STEP_BUTTON = re.compile(r"^(Next|Review|Continue|Submit application)$")
FOLLOW = re.compile(r"^follow\b", re.I)
FILE_NAME = re.compile(r"\.(pdf|docx?)$", re.I)
YES = {"yes", "y", "true", "ok", "agree", "i agree"}
MAX_STEPS = 12
DIALOG_MS = 15_000
OPEN_TRIES = 3
ADVANCE_MS = 8_000
LOAD_MS = 15_000
PAGE_MS = 20_000  # the job page renders its Apply button after domcontentloaded
CONFIRM_MS = 15_000
UPLOAD_MS = 10_000
CLICK_MS = 5_000

READ_JS = """
(dlg) => {
  const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
  const doc = dlg.ownerDocument;
  const visible = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const textOf = id => { const e = id && doc.getElementById(id); return e ? clean(e.textContent) : ''; };
  const forLabel = e => {
    if (!e.id) return '';
    const l = dlg.querySelector('label[for="' + CSS.escape(e.id) + '"]');
    return l ? clean(l.textContent) : '';
  };
  const wrapLabel = e => { const l = e.closest('label'); return l ? clean(l.textContent) : ''; };
  const named = e => clean(e.getAttribute('aria-label')) ||
    clean((e.getAttribute('aria-labelledby') || '').split(' ').map(textOf).join(' '));
  const fieldLabel = e => forLabel(e) || named(e) || wrapLabel(e);
  // LinkedIn's yes/no radios: an empty <label for>, aria-label = the question, the option text in a sibling <p>.
  const ownText = e => {
    for (let p = e.parentElement; p && p !== dlg; p = p.parentElement) {
      if (p.querySelectorAll('input[type="radio"]').length > 1) break;
      const t = clean(p.textContent); if (t) return t;
    }
    return '';
  };
  const bare = t => t.replace(/[\\s*]+/g, ' ').trim().toLowerCase();
  const optionLabel = (e, group) => {
    const aria = clean(e.getAttribute('aria-label'));
    const ariaIsQuestion = aria && bare(group).startsWith(bare(aria));
    return forLabel(e) || wrapLabel(e) || (aria && !ariaIsQuestion ? aria : '') || ownText(e) || aria;
  };
  const groupLabel = (e, fs) => {
    if (fs) {
      const lg = fs.querySelector('legend');
      if (lg && clean(lg.textContent)) return clean(lg.textContent);
      const n = named(fs); if (n) return n;
      const prev = fs.previousElementSibling;
      if (prev && clean(prev.textContent)) return clean(prev.textContent);
    }
    return named(e);
  };
  let n = 0;
  const tag = e => { e.setAttribute('data-ea', String(n)); return n++; };
  const out = [], groups = new Map();
  for (const e of dlg.querySelectorAll('input, select, textarea')) {
    const t = (e.getAttribute('type') || '').toLowerCase();
    const tagName = e.tagName.toLowerCase();
    if (tagName === 'input' && ['hidden', 'file', 'submit', 'button', 'image', 'reset', 'password'].includes(t)) continue;
    const box = t === 'radio' || t === 'checkbox';
    if (!box && !visible(e)) continue;
    if (t === 'radio') {
      const fs = e.closest('fieldset');
      const key = e.name || (fs ? 'fs' : 'g');
      let g = groups.get(key);
      if (!g) {
        g = {kind: 'radio', label: groupLabel(e, fs), required: !!(fs && fs.getAttribute('aria-required') === 'true'),
             value: '', options: []};
        groups.set(key, g); out.push(g);
      }
      if (e.required) g.required = true;
      const oi = tag(e);
      const ol = optionLabel(e, g.label);
      g.options.push({idx: oi, label: ol, checked: e.checked});
      if (e.checked) g.value = ol;
      continue;
    }
    const f = {idx: tag(e), label: fieldLabel(e), required: e.required || e.getAttribute('aria-required') === 'true',
               value: '', options: []};
    if (t === 'checkbox') {
      f.kind = 'checkbox'; f.checked = e.checked; f.value = e.checked ? 'yes' : '';
      // LinkedIn's declarations: an empty <label for>, "Confirmed" in a sibling <p>, and the statement (with
      // its required "*") in the text just before the fieldset. The statement is the question.
      const own = f.label || ownText(e);
      const fs = e.closest('fieldset');
      const prompt = fs ? groupLabel(e, fs) : '';
      f.label = prompt && prompt !== own ? prompt : own;
    }
    else if (tagName === 'select') {
      f.kind = 'select';
      for (const o of e.options) {
        const txt = clean(o.textContent);
        if (o.value === '' || /^select an option$/i.test(txt)) continue;
        f.options.push({label: txt || o.value, value: o.value});
      }
      const cur = e.selectedOptions[0];
      f.value = cur && cur.value !== '' && !/^select an option$/i.test(clean(cur.textContent)) ? clean(cur.textContent) : '';
    } else if (tagName === 'textarea') { f.kind = 'textarea'; f.value = e.value; }
    else {
      const combo = e.getAttribute('role') === 'combobox' || e.getAttribute('aria-autocomplete') === 'list' ||
                    e.getAttribute('aria-haspopup') === 'listbox';
      f.kind = combo ? 'typeahead' : (t === 'number' || e.getAttribute('inputmode') === 'numeric' ||
                                      e.getAttribute('inputmode') === 'decimal') ? 'numeric' : 'text';
      f.value = e.value;
    }
    out.push(f);
  }
  return out;
}
"""

# The text of the step: "2/4 pages" (progress) plus the first heading-ish line; changes when a step advances.
SIGNATURE_JS = """
(dlg) => {
  const t = (dlg.innerText || '').replace(/\\s+/g, ' ');
  const m = t.match(/(\\d+)\\s*\\/\\s*(\\d+)\\s*pages?/i) || t.match(/(\\d+)\\s*percent complete/i);
  return (m ? m[0] : '') + '|' + t.slice(0, 300);
}
"""

ERROR_JS = """
(dlg) => {
  // A toast ("Resume uploaded successfully") is a role=alert inside the dialog too: not an error.
  const toast = (e) => !!e.closest('section')?.querySelector('[data-testid="toasts-title"]') || /success/i.test(e.textContent || '');
  const bad = [...dlg.querySelectorAll('[aria-invalid="true"], [role="alert"]')].filter(e => !toast(e))
    .map(e => e.getAttribute('aria-label') || e.textContent);
  const t = (dlg.innerText || '').replace(/\\s+/g, ' ');
  const m = t.match(/(invalid input|please enter[^.]*|enter a (valid|decimal)[^.]*|make a selection[^.]*|required)/i);
  return (bad.join(' ').trim() || (m ? m[0] : '')).slice(0, 200);
}
"""


# Fields LinkedIn rejected after Next: the field's question (aria-label or label) and the message shown
# with it, found by walking up from each field to the nearest box holding that field alone.
INVALID_JS = """
(dlg) => {
  const MSG = /(invalid input|please enter[^.]*|enter a (?:valid|decimal|whole)[^.]*)/i;
  const out = [];
  for (const f of dlg.querySelectorAll('input:not([type=hidden]):not([type=radio]):not([type=checkbox]):not([type=file]), textarea')) {
    let box = f.parentElement;
    for (let i = 0; i < 4 && box && box !== dlg; i++, box = box.parentElement) {
      if (box.querySelectorAll('input, textarea, select').length > 1) break;
      const m = (box.innerText || '').match(MSG);
      if (m) {
        const id = f.id && dlg.querySelector(`label[for="${CSS.escape(f.id)}"]`);
        const label = (f.getAttribute('aria-label') || (id && id.innerText) || '').replace(/\\s+/g, ' ').replace(/\\*$/, '').trim();
        if (label) out.push({label, msg: m[0]});
        break;
      }
    }
  }
  return out;
}
"""
NUMERIC_MSG = re.compile(r"invalid input|decimal|whole number|number", re.I)


@dataclass
class _Plan:
    questions: list[Question] = field(default_factory=list)
    used: list[int] = field(default_factory=list)


def is_challenge_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return "/checkpoint/" in path or "/authwall" in path or path.startswith(("/login", "/uas/"))


CHALLENGE_JS = """
(args) => {
  const [overlays, text, frame] = args;
  const re = new RegExp(text, 'i'), fre = new RegExp(frame, 'i');
  for (const f of document.querySelectorAll('iframe')) {
    if (fre.test(f.getAttribute('src') || '') || fre.test(f.getAttribute('title') || '')) return true;
  }
  for (const o of document.querySelectorAll(overlays)) {
    if (re.test(o.innerText || '')) return true;
  }
  return false;
}
"""


async def has_challenge(page: Page) -> bool:
    """A CAPTCHA, checkpoint or verification in the dialog, an overlay or an iframe (never the page body)."""
    try:
        return bool(await page.evaluate(CHALLENGE_JS, [OVERLAYS, CHALLENGE_TEXT.pattern, CHALLENGE_FRAME.pattern]))
    except PlaywrightError:
        return False


async def raise_if_challenge(page: Page, check_text: bool = False) -> None:
    """A checkpoint, authwall, login page or CAPTCHA means the owner has to act: never fill or solve it."""
    if is_challenge_url(page.url):
        raise PortalChallenge(NEEDS_LOGIN_MESSAGE)
    if check_text:
        if await page.locator(SIGNED_OUT).count() or await has_challenge(page):
            raise PortalChallenge(NEEDS_LOGIN_MESSAGE)


def unwrap_link(href: str) -> str:
    """LinkedIn wraps outbound links as /safety/go/?url=<encoded target>; the target is what we want."""
    parsed = urlparse(href)
    if parsed.path.startswith("/safety/go"):
        target = parse_qs(parsed.query).get("url")
        if target:
            return unquote(target[0])
    return href


async def apply_on_page(page: Page, bank: AnswerBank, resume_path: Path, company: str,
                        takeover: TakeoverSession | None = None) -> ApplyResult:
    """From an opened job page: Easy Apply through the dialog, or hand back the external Apply link.
    In a take-over a challenge page is handed to the owner (who solves it) instead of raising."""
    try:
        return await _apply_on_page(page, bank, resume_path, company, takeover)
    except PortalChallenge:
        if takeover is None:
            raise
        return await drive(takeover, page, challenge_result(), confirmed=lambda: is_sent(page),
                           resume=None)


async def _apply_on_page(page: Page, bank: AnswerBank, resume_path: Path, company: str,
                         takeover: TakeoverSession | None) -> ApplyResult:
    await raise_if_challenge(page)
    try:
        await page.locator(f"{EASY_APPLY}, {EXTERNAL_APPLY}").first.wait_for(state="attached", timeout=PAGE_MS)
    except PlaywrightError:
        pass  # decided below: a challenge, or no Apply button at all
    button = page.locator(EASY_APPLY).first
    if not await button.count():
        await raise_if_challenge(page, check_text=True)
        link = page.locator(EXTERNAL_APPLY).first
        href = await link.get_attribute("href") if await link.count() else None
        if href:
            return ApplyResult("failed", reason="Not Easy Apply", external_url=unwrap_link(href))
        if await page_says_closed(page):
            return ApplyResult("failed", reason=CLOSED_REASON, closed=True)
        return ApplyResult("failed", reason="Apply button not found")
    # The button is drawn before LinkedIn's scripts wire it up, so an early click can do nothing: retry.
    for attempt in range(OPEN_TRIES):
        if attempt and await page.locator(DIALOG).first.is_visible():
            break  # the previous click opened it late
        # no_wait_after: the click can start a slow navigation (seen live: a 5 s timeout after
        # "click action done"); the dialog wait below decides whether it opened.
        await button.click(timeout=CLICK_MS, no_wait_after=True)
        try:
            await page.locator(DIALOG).first.wait_for(state="visible", timeout=DIALOG_MS // OPEN_TRIES)
            break
        except PlaywrightError:
            await raise_if_challenge(page, check_text=True)
    else:
        return ApplyResult("failed", reason="Easy Apply dialog did not open")
    return await run_dialog(page, bank, resume_path, company, takeover=takeover)


async def _wait_for_step(page: Page, confirm_ms: int = LOAD_MS) -> bool:
    """The dialog opens with a spinner and no buttons: wait until a step button shows before reading it."""
    button = page.locator(DIALOG).first.get_by_role("button", name=STEP_BUTTON)
    try:
        await button.first.wait_for(state="visible", timeout=LOAD_MS)
        return True
    except PlaywrightError:
        return False


async def is_sent(page: Page) -> bool:
    """LinkedIn's "sent" message is showing (inside the dialog, an alert region or a toast)."""
    try:
        return await page.locator(SENT_REGIONS).get_by_text(SENT_TEXT).first.is_visible()
    except PlaywrightError:
        return False


async def run_dialog(page: Page, bank: AnswerBank, resume_path: Path, company: str,
                     confirm_ms: int = CONFIRM_MS, takeover: TakeoverSession | None = None) -> ApplyResult:
    used: list[int] = []  # answer-bank entries used on any step

    async def stop(dlg, result: ApplyResult) -> ApplyResult:
        """End the run at a step it cannot complete. With a take-over the owner gets the open dialog first;
        "I'm done" then re-reads it (sent = applied; a question resumes the stepper once)."""
        if takeover is not None:
            handed = await drive(takeover, page, result, confirmed=lambda: is_sent(page),
                                 resume=lambda: run_dialog(page, bank, resume_path, company, confirm_ms,
                                                           takeover=takeover))
            if handed is not result:
                if handed.outcome == "applied":
                    await _close_confirmation(page)
                return handed  # applied, or the resumed run (which stopped itself)
        return await _stop(page, dlg, result)

    for _ in range(MAX_STEPS):
        await raise_if_challenge(page)
        dlg = page.locator(DIALOG).first
        if not await _wait_for_step(page):
            await raise_if_challenge(page, check_text=True)
            return await stop(dlg, ApplyResult("failed", reason="Easy Apply dialog did not load",
                                                      used_entry_ids=tuple(used)))
        fields = await dlg.evaluate(READ_JS)
        plan = _Plan(used=used)
        failure = await _fill(page, dlg, fields, bank, resume_path, plan)
        if failure:
            return await stop(dlg, ApplyResult("failed", reason=failure, used_entry_ids=tuple(plan.used)))
        if plan.questions:  # also on the Submit step: never submit with a required field unanswered
            return await stop(dlg, ApplyResult("needs_answer", questions=tuple(plan.questions),
                                                      used_entry_ids=tuple(plan.used)))
        if await dlg.get_by_role("button", name="Submit application", exact=True).count():
            async with submit_guard(takeover):
                return await _review_and_submit(page, dlg, confirm_ms, used)
        advance = dlg.get_by_role("button", name=re.compile(r"^(Next|Review|Continue)$"))
        if not await advance.count():
            return await stop(dlg, ApplyResult("failed", reason="No Next button in the Easy Apply dialog",
                                                      used_entry_ids=tuple(plan.used)))
        before = await dlg.evaluate(SIGNATURE_JS)
        await advance.first.click(timeout=CLICK_MS)
        if not await _changed(page, before):
            await raise_if_challenge(page, check_text=True)  # a CAPTCHA overlay is the owner's, not a failed job
            rejected = await _rejected_questions(page)
            if rejected:  # a saved answer LinkedIn will not take (e.g. "1 Month" in a number box): ask the owner
                return await stop(dlg, ApplyResult("needs_answer", questions=rejected,
                                                   reason="LinkedIn did not accept the saved answer",
                                                   used_entry_ids=tuple(plan.used)))
            problem = await _error_text(page)
            return await stop(dlg, ApplyResult(
                "failed", reason="Easy Apply step did not advance" + (f": {problem}" if problem else ""),
                used_entry_ids=tuple(plan.used)))
    return await _stop(page, page.locator(DIALOG).first, ApplyResult("failed", reason="Easy Apply has too many steps"))


async def _changed(page: Page, before: str) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + ADVANCE_MS / 1000
    while loop.time() < deadline:
        dlg = page.locator(DIALOG).first
        try:
            if not await dlg.count() or await dlg.evaluate(SIGNATURE_JS) != before:
                return True
        except PlaywrightError:
            return True  # the dialog was replaced under us: it moved
        await asyncio.sleep(0.15)
    return False


async def _rejected_questions(page: Page) -> tuple[Question, ...]:
    try:
        found = await page.locator(DIALOG).first.evaluate(INVALID_JS)
    except PlaywrightError:
        return ()
    return tuple(Question(f["label"], "number" if NUMERIC_MSG.search(f["msg"]) else "text", ())
                 for f in found if f.get("label"))


async def _error_text(page: Page) -> str:
    try:
        return str(await page.locator(DIALOG).first.evaluate(ERROR_JS))
    except PlaywrightError:
        return ""


async def _stop(page: Page, dlg, result: ApplyResult) -> ApplyResult:
    """End without submitting: keep the dialog HTML for local debugging, then discard the draft."""
    html = None
    try:
        html = await dlg.evaluate("e => e.outerHTML")
    except PlaywrightError:
        pass
    await discard(page)
    return replace(result, page_html=html)


async def discard(page: Page) -> None:
    """Close the dialog and choose Discard (never Save) when LinkedIn asks about the draft."""
    try:
        dismiss = page.locator(DIALOG).first.get_by_role("button", name="Dismiss")
        if await dismiss.count():
            await dismiss.first.click(timeout=CLICK_MS)
            discard_button = page.get_by_role("button", name="Discard", exact=True)
            try:
                await discard_button.first.wait_for(state="visible", timeout=1500)
                await discard_button.first.click(timeout=CLICK_MS)
            except PlaywrightError:
                pass
    except PlaywrightError:
        pass


async def _review_and_submit(page: Page, dlg, confirm_ms: int, used: list[int]) -> ApplyResult:
    follow = dlg.locator('input[type="checkbox"][aria-label^="Follow"]')
    for i in range(await follow.count()):
        box = follow.nth(i)
        # Off-screen like every LinkedIn checkbox: a DOM click on the node, judged on that node.
        await box.scroll_into_view_if_needed(timeout=CLICK_MS)
        if await box.evaluate("e => { if (e.checked) e.click(); return e.checked; }", timeout=CLICK_MS):
            raise PlaywrightError("Could not untick Follow")
    unconfirmed = ApplyResult("failed", reason=SUBMIT_UNCONFIRMED, used_entry_ids=tuple(used))
    try:
        await dlg.get_by_role("button", name="Submit application", exact=True).click(timeout=CLICK_MS)
    except PlaywrightError:
        # The click may or may not have landed: never guess "not sent", and never retry it.
        return unconfirmed
    # LinkedIn's "sent" message counts only inside the dialog, an alert region or a toast, never the page body.
    sent = page.locator(SENT_REGIONS).get_by_text(SENT_TEXT).first
    try:
        await sent.wait_for(state="visible", timeout=confirm_ms)
    except PlaywrightError:
        return unconfirmed
    await _close_confirmation(page)
    return ApplyResult("applied", used_entry_ids=tuple(used))


async def _close_confirmation(page: Page) -> None:
    for name in ("Done", "Dismiss"):
        button = page.get_by_role("button", name=name, exact=True)
        try:
            if await button.count():
                await button.first.click(timeout=CLICK_MS)
                return
        except PlaywrightError:
            return


def _clean(label: str) -> tuple[str, bool]:
    text = " ".join((label or "").split())
    star = text.endswith("*")
    return text.rstrip("*").strip(), star


def _is_resume_group(f: dict) -> bool:
    return f["kind"] == "radio" and bool(f["options"]) and all(FILE_NAME.search(o["label"]) for o in f["options"])


async def _fill(page: Page, dlg, fields: list[dict], bank: AnswerBank, resume_path: Path, plan: _Plan) -> str | None:
    """Fill what the bank can answer; queue each required unanswered field as a Question.
    Returns a failure reason, or None."""
    resumed = False
    done: set[tuple[str, str, int]] = set()
    # LinkedIn re-renders a step after a selection, dropping our data-ea tags, so the step is re-read after
    # every action and fields are tracked by (kind, label, n-th of that label), never by a stale tag.
    while True:
        f = _next_field(fields, done)
        if f is None:
            break
        resumed = resumed or _is_resume_group(f)
        acted = await _fill_one(page, dlg, f, bank, resume_path, plan)
        if isinstance(acted, str):
            return acted
        if acted:
            fields = await dlg.evaluate(READ_JS)
    if not resumed:
        return await _upload_if_offered(page, dlg, resume_path)
    return None


def _key(fields: list[dict], i: int) -> tuple[str, str, int]:
    f = fields[i]
    nth = sum(1 for g in fields[:i] if g["kind"] == f["kind"] and g["label"] == f["label"])
    return (f["kind"], f["label"], nth)


def _next_field(fields: list[dict], done: set) -> dict | None:
    for i in range(len(fields)):
        k = _key(fields, i)
        if k not in done:
            done.add(k)
            return fields[i]
    return None


async def _fill_one(page: Page, dlg, f: dict, bank: AnswerBank, resume_path: Path, plan: _Plan) -> bool | str:
    """Handle one field. Returns a failure reason, True when the page was changed, False otherwise."""
    label, star = _clean(f["label"])
    required = f["required"] or star
    if _is_resume_group(f):
        reason = await _resume(page, dlg, f, resume_path)
        return reason if reason else True
    if f["kind"] == "checkbox":
        if FOLLOW.match(label):
            return False  # the review page's "Follow <company>" box is handled on submit
        q = Question(label, "choice", ("Yes", "No"))
        hit = bank.resolve(q, exact_only=True)  # R17: consent-style boxes only from an exact answer
        if hit is not None and str(hit.value).strip().lower() in YES:
            plan.used.append(hit.entry_id)
            if not f["checked"]:
                await _tick(dlg.locator(f'[data-ea="{f["idx"]}"]'))
                return True
        elif required:  # a pre-ticked box is no answer either
            plan.questions.append(q)
        return False
    if f["value"] and f["value"].strip():
        return False  # keep what LinkedIn prefilled
    if not required and not label:
        return False
    if f["kind"] in ("select", "radio"):
        options = tuple(o["label"] for o in f["options"])
        q = Question(label, "choice", options)
    elif f["kind"] == "numeric" or (f["kind"] == "text" and re.match(r"how many|number of", label, re.I)):
        q = Question(label, "number")
    else:
        q = Question(label, "text")
    hit = bank.resolve(q)
    if hit is None:
        if required:
            plan.questions.append(q)
        return False
    value = str(hit.value)
    reason = await _apply_value(page, dlg, f, label, value)
    if reason == NOT_AMONG_OPTIONS:  # the saved answer is not one of this question's options: ask the owner
        plan.questions.append(q)
        return False
    if reason:
        return reason
    plan.used.append(hit.entry_id)
    return True


NOT_AMONG_OPTIONS = "not among options"


async def _tick(box) -> None:
    """Select a radio/checkbox. LinkedIn hides the real input off-screen (Playwright's check() refuses it) and
    re-renders the step right after a change, so click the node itself and judge the result on that node."""
    await box.scroll_into_view_if_needed(timeout=CLICK_MS)
    if not await box.evaluate("e => { if (!e.checked) e.click(); return e.checked; }", timeout=CLICK_MS):
        raise PlaywrightError("Could not select the option")


async def _apply_value(page: Page, dlg, f: dict, label: str, value: str) -> str | None:
    target = dlg.locator(f'[data-ea="{f["idx"]}"]') if f["kind"] != "radio" else None
    if f["kind"] == "select":
        match = next((o for o in f["options"] if o["label"] == value), None)
        if match is None:
            return NOT_AMONG_OPTIONS
        try:
            await target.select_option(value=match["value"], timeout=CLICK_MS)
        except PlaywrightError:
            return NOT_AMONG_OPTIONS
    elif f["kind"] == "radio":
        for o in f["options"]:
            if o["label"] == value:
                radio = dlg.locator(f'[data-ea="{o["idx"]}"]')
                await _tick(radio)
                return None
        return NOT_AMONG_OPTIONS
    elif f["kind"] == "typeahead":
        await target.click(timeout=CLICK_MS)
        await target.press_sequentially(value, delay=40)
        option = page.get_by_role("option").filter(has_text=re.compile(re.escape(value), re.I)).first
        try:
            await option.wait_for(state="visible", timeout=ADVANCE_MS)
        except PlaywrightError:
            return f"No suggestion for '{label}'"
        await option.click(timeout=CLICK_MS)
    else:
        await target.fill(value, timeout=CLICK_MS)
    return None


async def _upload_if_offered(page: Page, dlg, resume_path: Path) -> str | None:
    """A step with no saved-resume radios (a fresh account) but an upload control: upload ours."""
    has_button = await dlg.get_by_role("button", name=re.compile(r"upload resume", re.I)).count()
    if has_button or await dlg.locator('input[type="file"]').count() == 1:
        return await _resume(page, dlg, {"options": []}, resume_path)
    return None


async def _resume(page: Page, dlg, group: dict, resume_path: Path) -> str | None:
    """Select our resume when LinkedIn lists a file of the same name, else upload `resume_path`."""
    name = resume_path.name.casefold()
    for o in group["options"]:
        if o["label"].casefold() == name:
            if not o["checked"]:
                await _tick(dlg.locator(f'[data-ea="{o["idx"]}"]'))
            return None
    file_input = dlg.locator('input[type="file"]')
    if await file_input.count():
        await file_input.first.set_input_files(str(resume_path))
    else:
        upload = dlg.get_by_role("button", name=re.compile(r"upload resume", re.I))
        if not await upload.count():
            return "No resume upload control in the Easy Apply dialog"
        async with page.expect_file_chooser(timeout=UPLOAD_MS) as chooser:
            await upload.first.click(timeout=CLICK_MS)
        await (await chooser.value).set_files(str(resume_path))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + UPLOAD_MS / 1000
    while loop.time() < deadline:
        labels = await dlg.locator('input[type="radio"]').evaluate_all(
            "els => els.filter(e => e.checked).map(e => e.getAttribute('aria-label') || '')")
        shown = (await dlg.inner_text()).casefold()
        if any(label.casefold() == name for label in labels) or name in shown:
            return None
        await asyncio.sleep(0.2)
    return "Resume upload was not confirmed"
