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
from jobapp.portals.base import PortalNeedsLogin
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
    assert result.reason == "No confirmation after submit"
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
    await page.set_content("<main><h1>Let's do a quick security check</h1></main>")
    with pytest.raises(PortalNeedsLogin):
        await easy_apply.apply_on_page(page, bank(), resume, "Example Corp")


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
