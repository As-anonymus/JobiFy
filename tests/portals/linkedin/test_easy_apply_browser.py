"""Browser tests for the Easy Apply stepper: a throwaway headless Chrome over scrubbed fixtures.

Each fixture is the (scrubbed) recorded dialog of one step, loaded with `set_content`. A small stand-in
for LinkedIn's scripts swaps in the next step when Next/Review is clicked, swaps in a "sent" dialog
when Submit application is clicked (unless told not to), and fakes the resume upload. Every request is
aborted and Chrome runs behind a dead proxy, so nothing reaches a live site."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from playwright.async_api import async_playwright

from helpers import FIXTURES
from jobapp.answers import AnswerBank
from jobapp.models import AnswerEntry
from jobapp.portals.base import SUBMIT_UNCONFIRMED, PortalNeedsLogin
from jobapp.portals.linkedin import easy_apply

pytestmark = pytest.mark.browser

DIR = FIXTURES / "linkedin"

SHIM_JS = """
(() => {
window.__clicks = []; window.__snaps = []; window.__uploaded = null; window.__i = 0;
const dlg = () => document.querySelector('dialog');
const snap = () => {
  const d = dlg(); if (!d) return;
  window.__snaps.push({
    values: [...d.querySelectorAll('input:not([type=radio]):not([type=checkbox]),select,textarea')].map(e => e.value),
    checked: [...d.querySelectorAll('input[type=radio],input[type=checkbox]')].filter(e => e.checked)
              .map(e => e.getAttribute('aria-label') || e.id),
  });
};
document.addEventListener('click', ev => {
  const b = ev.target.closest('button'); if (!b) return;
  const t = b.textContent.trim(); window.__clicks.push(t);
  if (t === 'Next' || t === 'Review') {
    snap();
    if (window.__i + 1 < window.__steps.length) { window.__i += 1; dlg().outerHTML = window.__steps[window.__i]; }
  } else if (t === 'Submit application') {
    snap();
    if (window.__confirm) dlg().outerHTML = window.__sent;
  } else if (t === 'Upload resume') {
    const input = document.createElement('input'); input.type = 'file';
    input.onchange = () => {
      const name = input.files[0].name; window.__uploaded = name;
      for (const r of document.querySelectorAll('input[type=radio]')) r.checked = false;
      const r = document.createElement('input'); r.type = 'radio'; r.setAttribute('aria-label', name); r.checked = true;
      document.querySelector('fieldset').appendChild(r);
    };
    input.click();
  } else if (t === 'Done' || (b.getAttribute('aria-label') === 'Dismiss')) { dlg().remove(); }
});
})();
"""


def fx(name: str) -> str:
    return (DIR / name).read_text()


@pytest.fixture
async def page():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome", headless=True,
            proxy={"server": "http://127.0.0.1:9"},
            ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"],
        )
        ctx = await browser.new_context()
        await ctx.route("**/*", lambda route: route.abort())
        p = await ctx.new_page()
        try:
            yield p
        finally:
            await ctx.close()
            await browser.close()


async def load(page, *steps: str, confirm: bool = True) -> None:
    await page.set_content("<body>" + fx(steps[0]) + "</body>")
    await page.add_script_tag(content=f"window.__steps = {json.dumps([fx(s) for s in steps])};"
                                      f"window.__sent = {json.dumps(fx('sent.html'))};"
                                      f"window.__confirm = {json.dumps(confirm)};" + SHIM_JS)


async def clicks(page) -> list[str]:
    return await page.evaluate("window.__clicks")


async def snaps(page) -> list[dict]:
    return await page.evaluate("window.__snaps")


def bank(*pairs: tuple[str, str], kind: str = "text") -> AnswerBank:
    return AnswerBank([AnswerEntry(id=i, label=label, answer=answer, aliases=[], kind=kind)
                       for i, (label, answer) in enumerate(pairs, start=1)])


@pytest.fixture(autouse=True)
def short_page_wait(monkeypatch):
    monkeypatch.setattr(easy_apply, "PAGE_MS", 2_000)


@pytest.fixture
def resume(tmp_path) -> Path:
    path = tmp_path / "Resume_Person.pdf"
    path.write_bytes(b"%PDF-1.4 our resume")
    return path


async def run(page, bank_=None, resume_path=None, company="Example Corp", **kw):
    return await easy_apply.run_dialog(page, bank_ or bank(), resume_path, company, **kw)


async def test_contact_step_keeps_prefill_and_advances(page, resume):
    await load(page, "step_contact.html", "step_review.html")
    result = await run(page, resume_path=resume)
    assert result.outcome == "applied"
    first = (await snaps(page))[0]
    assert first["values"] == ["person@example.com", "in", "9000000000"]
    assert (await clicks(page))[:2] == ["Next", "Submit application"]


@pytest.mark.parametrize("listed", [True, False])
async def test_resume_step_selects_or_uploads_our_resume(page, tmp_path, listed):
    name = "Resume_Person.pdf" if listed else "Fresh Resume.pdf"
    path = tmp_path / name
    path.write_bytes(b"%PDF-1.4 bytes")
    await load(page, "step_resume.html", "step_review.html")
    # Start with the other file selected, so selecting ours is a real action.
    await page.evaluate("document.getElementById('_r_1u_').checked = true")
    result = await run(page, resume_path=path)
    assert result.outcome == "applied"
    first = (await snaps(page))[0]
    assert first["checked"] == [name]
    assert await page.evaluate("window.__uploaded") == (None if listed else name)


async def test_question_answered_from_bank(page, resume):
    await load(page, "step_questions.html", "step_review.html")
    answers = bank(("How many years of work experience do you have with Data Engineering", "4"),
                   ("What is your level of proficiency in English", "Professional"))
    result = await run(page, answers, resume)
    assert result.outcome == "applied"
    assert sorted(result.used_entry_ids) == [1, 2]
    first = (await snaps(page))[0]
    assert first["values"] == ["Professional", "4"]


async def test_prefilled_answer_is_kept_not_overwritten(page, resume):
    await load(page, "step_questions_prefilled.html", "step_review.html")
    answers = bank(("How many years of work experience do you have with Data Science", "9"))
    result = await run(page, answers, resume)
    assert result.outcome == "applied"
    assert (await snaps(page))[0]["values"] == ["3"]
    assert result.used_entry_ids == ()


async def test_unanswered_required_returns_needs_answer(page, resume):
    await load(page, "step_questions.html", "step_review.html")
    answers = bank(("What is your level of proficiency in English", "Professional"))
    result = await run(page, answers, resume)
    assert result.outcome == "needs_answer"
    assert [q.text for q in result.questions] == ["How many years of work experience do you have with Data Engineering?"]
    assert result.questions[0].kind == "number"
    assert result.page_html and "Data Engineering" in result.page_html
    seen = await clicks(page)
    assert "Submit application" not in seen and "Next" not in seen and "Review" not in seen
    assert seen == [""]  # only the icon-only Dismiss button: the dialog is discarded


async def test_other_field_kinds_radio_textarea_numeric_and_consent(page, resume):
    await load(page, "step_kinds.html", "step_review.html")
    # Consent-style checkbox: only an exact answer ticks it; no exact answer makes it a question.
    answers = bank(("Are you authorized to work in India", "Yes"), ("Expected CTC in lakhs", "12.5"))
    result = await run(page, answers, resume)
    assert result.outcome == "needs_answer"
    assert [q.text for q in result.questions] == ["I agree to the terms"]
    answers = bank(("Are you authorized to work in India", "Yes"), ("Expected CTC in lakhs", "12.5"),
                   ("I agree to the terms", "Yes"), kind="text")
    await load(page, "step_kinds.html", "step_review.html")
    result = await run(page, answers, resume)
    assert result.outcome == "applied"
    first = (await snaps(page))[0]
    assert first["checked"] == ["Yes", "cb1"]
    assert first["values"] == ["", "12.5"]  # the optional textarea has no answer and stays empty


async def test_review_unticks_follow_submits_and_waits_for_sent_confirmation(page, resume):
    await load(page, "step_review.html")
    result = await run(page, resume_path=resume)
    assert result.outcome == "applied"
    first = (await snaps(page))[0]
    assert first["checked"] == []  # "Follow Example Corp" was unticked before Submit


async def test_review_without_sent_confirmation_is_failed(page, resume):
    await load(page, "step_review.html", confirm=False)
    result = await run(page, resume_path=resume, confirm_ms=600)
    assert result.outcome == "failed"
    assert result.reason == SUBMIT_UNCONFIRMED == "Submitted \u2014 no confirmation seen; check LinkedIn's Applied jobs"
    assert (await clicks(page)).count("Submit application") == 1


async def test_step_that_does_not_advance_is_failed_without_submitting(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "ADVANCE_MS", 400)
    await load(page, "step_contact.html")  # one step only: Next leaves the page unchanged
    result = await run(page, resume_path=resume)
    assert result.outcome == "failed"
    assert result.reason.startswith("Easy Apply step did not advance")
    assert "Submit application" not in await clicks(page)


@pytest.mark.parametrize("url", [
    "https://www.linkedin.com/checkpoint/challenge/abc",
    "https://www.linkedin.com/authwall?trk=x",
    "https://www.linkedin.com/login?session_redirect=x",
    "https://www.linkedin.com/uas/login",
])
async def test_checkpoint_url_raises_needs_login(url):
    stub = SimpleNamespace(url=url)
    with pytest.raises(PortalNeedsLogin, match="LinkedIn needs you to sign in or verify"):
        await easy_apply.apply_on_page(stub, bank(), Path("x.pdf"), "Example Corp")


async def test_job_page_with_security_challenge_raises_needs_login(page, resume):
    await page.set_content("<main><h1>Data Scientist</h1></main>"
                           "<div role='dialog'><h2>Let's do a quick security check</h2></div>")
    with pytest.raises(PortalNeedsLogin):
        await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")


async def test_challenge_words_in_the_job_description_are_not_a_challenge(page, resume):
    await page.set_content("<main><p>We detect unusual activity and run a security verification checkpoint.</p></main>"
                           + fx("job_external.html"))
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.external_url == "https://careers.example.com/jobs/42?src=li"


async def test_job_url_containing_login_word_is_not_a_challenge():
    assert not easy_apply.is_challenge_url("https://www.linkedin.com/jobs/view/login-engineer-123")


async def test_no_easy_apply_returns_external_url(page, resume):
    await page.set_content(fx("job_external.html"))
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.outcome == "failed"
    assert result.external_url == "https://careers.example.com/jobs/42?src=li"


async def test_easy_apply_button_opens_the_dialog_and_applies(page, resume):
    await load(page, "job_easy_apply.html", "step_review.html")
    await page.evaluate("""() => {
      document.querySelector('button').addEventListener('click', () => {
        document.body.insertAdjacentHTML('beforeend', window.__steps[1]); });
    }""")
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.outcome == "applied"


async def test_waits_for_the_apply_button_of_a_job_page_still_rendering(page, resume):
    await load(page, "job_easy_apply.html", "step_review.html")
    await page.evaluate("""() => {
      const b = document.querySelector('button'); b.remove();
      setTimeout(() => {
        document.body.appendChild(b);
        b.addEventListener('click', () => document.body.insertAdjacentHTML('beforeend', window.__steps[1]));
      }, 1500);
    }""")
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.outcome == "applied"


async def test_easy_apply_click_before_the_page_is_wired_up_is_retried(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "DIALOG_MS", 1_500)
    await load(page, "job_easy_apply.html", "step_review.html")
    await page.evaluate("""() => setTimeout(() => document.querySelector('button').addEventListener('click',
      () => document.body.insertAdjacentHTML('beforeend', window.__steps[1])), 700)""")
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.outcome == "applied"


async def test_page_with_no_apply_button_at_all_gives_up_after_the_wait(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "PAGE_MS", 300)
    await page.set_content("<main><h1>Job</h1></main>")
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.outcome == "failed" and result.reason == "Apply button not found"


YES_NO = """<dialog open><div><p>Have you worked with Example Corp in the past ?*</p>
<fieldset role="radiogroup">
 <div><div><input id="y1" aria-label="Have you worked with Example Corp in the past ?" type="radio" name="rg1">
   <label for="y1"></label></div><div><p>Yes</p></div></div>
 <div><div><input id="n1" aria-label="Have you worked with Example Corp in the past ?" type="radio" name="rg1">
   <label for="n1"></label></div><div><p>No</p></div></div>
</fieldset></div><button type="button"><span>Next</span></button></dialog>"""


async def test_yes_no_radio_options_read_their_visible_text_not_the_question(page, resume):
    await page.set_content(YES_NO)
    fields = await page.locator("dialog").first.evaluate(easy_apply.READ_JS)
    group = next(f for f in fields if f["kind"] == "radio")
    assert group["label"].startswith("Have you worked with Example Corp")
    assert [o["label"] for o in group["options"]] == ["Yes", "No"]


async def test_offscreen_radio_is_still_selected(page, resume):
    await page.set_content(YES_NO.replace('type="radio"', 'type="radio" style="position:fixed;top:-900px;left:-900px"'))
    fields = await page.locator("dialog").first.evaluate(easy_apply.READ_JS)
    group = next(f for f in fields if f["kind"] == "radio")
    assert await easy_apply._apply_value(page, page.locator("dialog").first, group, group["label"], "No") is None
    assert await page.evaluate("document.getElementById('n1').checked") is True


async def test_step_rerendered_after_each_selection_is_still_filled(page, resume):
    """LinkedIn re-renders the step after a selection, which drops our data-ea tags (live: NielsenIQ)."""
    two = YES_NO.replace("</fieldset></div>", """</fieldset></div><div><p>Are you legally authorized to work here?*</p>
<fieldset role="radiogroup">
 <div><div><input id="y2" aria-label="Are you legally authorized to work here?" type="radio" name="rg2">
   <label for="y2"></label></div><div><p>Yes</p></div></div>
 <div><div><input id="n2" aria-label="Are you legally authorized to work here?" type="radio" name="rg2">
   <label for="n2"></label></div><div><p>No</p></div></div>
</fieldset></div>""", 1)
    await page.set_content(two)
    # Every change re-creates the dialog's inputs (same ids and state, no data-ea).
    await page.evaluate("""() => document.querySelector('dialog').addEventListener('change', () => {
      for (const e of document.querySelectorAll('dialog input')) {
        const n = e.cloneNode(true); n.removeAttribute('data-ea'); n.checked = e.checked; e.replaceWith(n);
      }
    })""")
    b = bank(("Have you worked with Example Corp in the past ?", "No"),
             ("Are you legally authorized to work here?", "Yes"), kind="choice")
    plan = easy_apply._Plan(used=[])
    dlg = page.locator("dialog").first
    fields = await dlg.evaluate(easy_apply.READ_JS)
    assert await easy_apply._fill(page, dlg, fields, b, resume, plan) is None
    assert plan.questions == []
    assert await page.evaluate("[document.getElementById('n1').checked, document.getElementById('y2').checked]") == [True, True]


DECLARATION = """<dialog open><div><p>I declare that the information I provided is true and accurate.*</p>
<fieldset aria-describedby="error-message-x"><div><div><div><div>
  <input id="c1" tabindex="0" type="checkbox"><label for="c1"></label></div><p>Confirmed</p></div></div></div>
</fieldset></div><button type="button"><span>Next</span></button></dialog>"""


async def test_declaration_checkbox_asks_the_statement_as_a_required_question(page, resume):
    await page.set_content(DECLARATION)
    dlg = page.locator("dialog").first
    plan = easy_apply._Plan(used=[])
    fields = await dlg.evaluate(easy_apply.READ_JS)
    assert await easy_apply._fill(page, dlg, fields, bank(), resume, plan) is None
    assert [q.text for q in plan.questions] == ["I declare that the information I provided is true and accurate."]
    assert await page.evaluate("document.getElementById('c1').checked") is False


async def test_offscreen_follow_box_is_unticked_before_submit(page, resume):
    await load(page, "step_review.html")
    boxes = await page.evaluate("""() => { const b = [...document.querySelectorAll('input[type=checkbox][aria-label^="Follow"]')];
      b.forEach(e => e.setAttribute('style', 'position:fixed;top:-900px;left:-900px')); return b.length; }""")
    assert boxes >= 1
    result = await run(page, resume_path=resume)
    assert result.outcome == "applied"
    assert (await snaps(page))[0]["checked"] == []


NEXT_BUTTON = "<button type='button'><span>Next</span></button>"


async def test_waits_for_the_step_buttons_of_a_loading_dialog(page, resume):
    await load(page, "step_contact.html", "step_review.html")
    await page.evaluate("""() => {
      const d = document.querySelector('dialog'); const b = d.querySelector('button:last-of-type');
      b.remove(); d.insertAdjacentHTML('beforeend', '<div role="progressbar">Loading</div>');
      setTimeout(() => { d.querySelector('[role=progressbar]').remove(); d.appendChild(b); }, 900);
    }""")
    result = await run(page, resume_path=resume)
    assert result.outcome == "applied"
    assert (await snaps(page))[0]["values"] == ["person@example.com", "in", "9000000000"]


async def test_dialog_that_never_loads_is_failed(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "LOAD_MS", 300)
    await page.set_content("<dialog open><div role='progressbar'>Loading</div></dialog>")
    result = await run(page, resume_path=resume)
    assert result.outcome == "failed" and result.reason == "Easy Apply dialog did not load"


async def test_submit_step_with_unanswered_required_field_is_needs_answer_and_not_submitted(page, resume):
    await load(page, "step_review.html")
    await page.evaluate("""() => document.querySelector('dialog hr').insertAdjacentHTML('beforebegin',
      '<input aria-label="Notice period in days" type="text" required value="">')""")
    result = await run(page, resume_path=resume)
    assert result.outcome == "needs_answer"
    assert [q.text for q in result.questions] == ["Notice period in days"]
    assert "Submit application" not in await clicks(page)


async def test_submit_step_with_resume_choice_uploads_ours_before_submitting(page, tmp_path):
    path = tmp_path / "Fresh Resume.pdf"
    path.write_bytes(b"%PDF-1.4 bytes")
    await load(page, "step_review.html")
    resume_html = fx("step_resume.html").split('<p>Resume*</p>')[1].split('<hr')[0]
    await page.evaluate("(h) => document.querySelector('dialog hr').insertAdjacentHTML('beforebegin', h)", resume_html)
    result = await run(page, resume_path=path)
    assert result.outcome == "applied"
    assert await page.evaluate("window.__uploaded") == "Fresh Resume.pdf"
    assert "Fresh Resume.pdf" in (await snaps(page))[0]["checked"]


async def test_no_saved_resumes_but_an_upload_button_uploads_ours(page, tmp_path):
    path = tmp_path / "Fresh Resume.pdf"
    path.write_bytes(b"%PDF-1.4 bytes")
    await load(page, "step_resume.html", "step_review.html")
    await page.evaluate("document.querySelectorAll('dialog input[type=radio]').forEach(r => r.remove())")
    result = await run(page, resume_path=path)
    assert result.outcome == "applied"
    assert await page.evaluate("window.__uploaded") == "Fresh Resume.pdf"


async def test_captcha_overlay_on_a_step_that_does_not_advance_raises_needs_login(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "ADVANCE_MS", 400)
    await load(page, "step_contact.html")
    await page.evaluate("h => document.body.insertAdjacentHTML('beforeend', h)",
                        "<div role='dialog'><p>Let's do a quick security check</p></div>")
    with pytest.raises(PortalNeedsLogin):
        await run(page, resume_path=resume)


async def test_sent_text_in_the_page_behind_the_dialog_is_not_a_confirmation(page, resume):
    await load(page, "step_review.html", confirm=False)
    await page.evaluate("document.body.insertAdjacentHTML('afterbegin', "
                        "'<main><p>Your application was sent to 40 candidates; application submitted early</p></main>')")
    result = await run(page, resume_path=resume, confirm_ms=500)
    assert result.outcome == "failed" and result.reason == SUBMIT_UNCONFIRMED


async def test_sent_confirmation_in_a_toast_counts(page, resume):
    await load(page, "step_review.html", confirm=False)
    await page.evaluate("""() => document.addEventListener('click', e => {
      if (e.target.closest('button') && e.target.closest('button').textContent.trim() === 'Submit application')
        document.body.insertAdjacentHTML('beforeend', '<div role="alert">Your application was sent to Example Corp</div>');
    })""")
    result = await run(page, resume_path=resume)
    assert result.outcome == "applied"


async def test_saved_answer_that_the_select_cannot_take_is_needs_answer_with_options(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "CLICK_MS", 300)
    await load(page, "step_questions.html", "step_review.html")
    await page.evaluate("document.querySelector('option[value=Professional]').disabled = true")
    answers = bank(("How many years of work experience do you have with Data Engineering", "4"),
                   ("What is your level of proficiency in English", "Professional"))
    result = await run(page, answers, resume)
    assert result.outcome == "needs_answer"
    [q] = result.questions
    assert q.text.startswith("What is your level of proficiency") and "Professional" in q.options
    assert "Submit application" not in await clicks(page)


async def test_preticked_consent_without_an_exact_answer_is_needs_answer(page, resume):
    await load(page, "step_kinds.html", "step_review.html")
    await page.evaluate("document.getElementById('cb1').checked = true")
    answers = bank(("Are you authorized to work in India", "Yes"), ("Expected CTC in lakhs", "12.5"))
    result = await run(page, answers, resume)
    assert result.outcome == "needs_answer"
    assert [q.text for q in result.questions] == ["I agree to the terms"]


async def test_closed_job_page_is_reported_closed(page, resume, monkeypatch):
    monkeypatch.setattr(easy_apply, "PAGE_MS", 300)
    await page.set_content("<main><h1>Job</h1><p>No longer accepting applications</p></main>")
    result = await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")
    assert result.outcome == "failed" and result.closed and result.reason.startswith("Job closed")


async def test_a_rejected_saved_answer_is_asked_again_and_toasts_are_not_errors(page):
    # Seen live (ARA Resources): "1 Month" in a number-only box, with a "Resume uploaded" toast in the dialog.
    await page.set_content("""<dialog open>
      <div><label for="np">What is your notice period ?*</label>
        <div><input id="np" aria-label="What is your notice period ?" type="text" value="1 Month">
        <div><span>Invalid input</span></div></div></div>
      <div><input aria-label="What is your current CTC ?" type="text" value="23"></div>
      <section><h2 data-testid="toasts-title">1 notification</h2><div role="alert"><p>Resume uploaded successfully</p></div></section>
    </dialog>""")
    qs = await easy_apply._rejected_questions(page)
    assert [(q.text, q.kind) for q in qs] == [("What is your notice period ?", "number")]
    assert "Resume uploaded" not in await easy_apply._error_text(page)
    assert "Invalid input" in await easy_apply._error_text(page)
