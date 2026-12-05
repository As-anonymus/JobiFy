"""Browser tests for the Workday step engine: a throwaway headless Chrome over the scrubbed fixtures.

Each fixture is loaded with `set_content`, plus a small stand-in for Workday's React widgets (the
fixtures have no scripts): a dropdown button appends its option popper at the end of `body` when
clicked, picking an option sets the button, Escape closes it; a prompt shows "Search Results" after
Enter and adds a pill when an option is clicked. Option lists come from the recorded JSON. Every
request is aborted and Chrome runs behind a dead proxy, so nothing reaches a live site.
"""
import json

import pytest
from playwright.async_api import async_playwright

from jobapp.answers import AnswerBank, Question
from jobapp.models import AnswerEntry
from jobapp.portals.workday.form import FieldView, read_step, fill_step
from helpers import FIXTURES, no_sleep

pytestmark = pytest.mark.browser

APPLY_DIR = FIXTURES / "workday" / "apply"


def fixture(name: str) -> str:
    return (APPLY_DIR / name).read_text()


def descriptors(name: str) -> list[str]:
    return [v["descriptor"] for v in json.loads(fixture(name))["body"]]


def questionnaire_options() -> dict[str, list[str]]:
    qs = json.loads(fixture("questionnaire.json"))["body"]["questions"]
    return {q["id"]: [a["answerText"] for a in sorted(q.get("possibleAnswers") or [], key=lambda a: a["order"])]
            for q in qs if q.get("possibleAnswers")}


SOURCES = descriptors("sources_values.json")
DEGREES = descriptors("degrees_values.json")
GENDERS = descriptors("gender_values.json")
QUESTION_OPTIONS = questionnaire_options()
OPTIONS = {"source": SOURCES, "country": ["India", "Spain"], "phoneType": ["Business", "Mobile", "Telephone"],
           "degree": DEGREES, "gender": GENDERS, **QUESTION_OPTIONS}
PROMPTS = {
    "fieldOfStudy": [*descriptors("fields_of_study_search.json"), "Biology", "Chemistry"],
    "countryPhoneCode": ["India (+91)", "Indonesia (+62)", "Spain (+34)"],
    "skills": ["Python", "SQL"],
}

SHIM_JS = """
(() => {
const OPTIONS = window.__OPTIONS, PROMPTS = window.__PROMPTS;
window.__nextClicks = 0;
let seq = 0;
const el = (tag, attrs = {}, text) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};
function closeListbox() {
  document.querySelectorAll('[data-popper-placement]').forEach(p => p.remove());
  document.querySelectorAll('button[aria-haspopup="listbox"][aria-expanded="true"]').forEach(b => {
    b.removeAttribute('aria-expanded'); b.removeAttribute('aria-controls');
  });
}
function openListbox(btn) {
  const id = 'z' + (++seq);
  btn.setAttribute('aria-expanded', 'true');
  btn.setAttribute('aria-controls', id);
  const ul = el('ul', {role: 'listbox', tabindex: '-1', id});
  const ph = el('li', {'data-value': '', role: 'option', 'aria-disabled': 'true', id: 'select-one'});
  ph.appendChild(el('div', {}, 'Select One'));
  ul.appendChild(ph);
  (OPTIONS[btn.name] || []).forEach((o, i) => {
    const li = el('li', {'data-value': 'v' + i, role: 'option', id: id + '-' + i});
    li.appendChild(el('div', {}, o));
    ul.appendChild(li);
  });
  const popper = el('div', {'data-behavior-click-outside-close': 'topmost', 'data-popper-placement': 'bottom'});
  popper.appendChild(el('div', {visibility: 'opened'})).appendChild(ul);
  setTimeout(() => document.body.appendChild(popper), 60);  // options appear after the click
}
function closePrompt() {
  document.querySelectorAll('[data-automation-id="responsiveMonikerPrompt"]').forEach(p => p.closest('[data-popper-placement]').remove());
}
function showPrompt(input, search) {
  closePrompt();
  const container = input.closest('[data-automation-id="multiSelectContainer"]');
  const key = input.id.split('--').pop();
  const all = PROMPTS[key] || [];
  const q = (input.value || '').toLowerCase();
  const items = search ? all.filter(o => o.toLowerCase().includes(q)) : all.slice(0, 2);
  const prompt = el('div', {'data-associated-widget': container.id, 'data-automation-id': 'responsiveMonikerPrompt',
                            'data-automation-type': 'singleSelectPrompt', 'aria-busy': 'true'});
  const popper = el('div', {'data-behavior-click-outside-close': 'topmost', 'data-popper-placement': 'bottom'});
  popper.appendChild(prompt);
  document.body.appendChild(popper);
  setTimeout(() => {
    if (search) {
      const header = el('div', {'data-automation-id': 'multiSelectHeader'});
      header.appendChild(el('div', {'data-automation-id': 'promptTitle', title: 'Search Results'}, 'Search Results'));
      header.appendChild(el('div', {}, '(' + items.length + ')'));
      prompt.appendChild(header);
    }
    const list = el('div', {'data-automation-id': 'activeListContainer', role: 'listbox'});
    items.forEach(o => {
      const item = el('div', {'data-automation-id': 'menuItem', role: 'option', 'aria-selected': 'false'});
      const leaf = el('div', {'data-automation-id': 'promptLeafNode'});
      leaf.appendChild(el('input', {type: 'radio', 'data-automation-id': 'radioBtn'}));
      leaf.appendChild(el('div', {'data-automation-id': 'promptOption', 'data-automation-label': o}, o));
      item.appendChild(leaf);
      list.appendChild(item);
    });
    prompt.appendChild(list);
    prompt.setAttribute('aria-busy', 'false');
  }, 120);
}
function pickPrompt(item) {
  const prompt = item.closest('[data-automation-id="responsiveMonikerPrompt"]');
  const container = document.getElementById(prompt.dataset.associatedWidget);
  const label = item.querySelector('[data-automation-id="promptOption"]').dataset.automationLabel;
  let ul = container.querySelector('[data-automation-id="selectedItemList"]');
  if (!ul) {
    ul = el('ul', {role: 'listbox', 'data-automation-id': 'selectedItemList'});
    container.querySelector('[data-automation-id="multiselectInputContainer"]').appendChild(ul);
  }
  ul.innerHTML = '';
  const li = el('li', {role: 'presentation', 'data-automation-id': 'menuItem'});
  const pill = el('div', {role: 'option', 'data-automation-id': 'selectedItem'});
  pill.appendChild(el('p', {'data-automation-id': 'promptOption', 'data-automation-label': label}, label));
  li.appendChild(pill);
  ul.appendChild(li);
  container.querySelector('[data-automation-id="promptAriaInstruction"]').textContent = '1 item selected, ' + label;
  container.querySelector('input').value = '';
  closePrompt();
}
document.addEventListener('click', (e) => {
  if (e.target.closest('[data-automation-id="pageFooterNextButton"], [data-automation-id="pageFooterBackButton"]')) {
    window.__nextClicks++;
    return;
  }
  const li = e.target.closest('[data-popper-placement] li[role="option"]');
  if (li) {
    if (li.getAttribute('aria-disabled') === 'true') return;
    const btn = document.querySelector('button[aria-controls="' + li.closest('ul').id + '"]');
    const label = li.textContent.trim();
    btn.textContent = label;
    btn.setAttribute('value', li.dataset.value);
    btn.nextElementSibling.value = li.dataset.value;
    closeListbox();
    return;
  }
  const item = e.target.closest('[data-automation-id="responsiveMonikerPrompt"] [data-automation-id="menuItem"]');
  if (item) { pickPrompt(item); return; }
  const btn = e.target.closest('button[aria-haspopup="listbox"]');
  if (btn) {
    const open = btn.getAttribute('aria-expanded') === 'true';
    closeListbox();
    if (!open) openListbox(btn);
    return;
  }
  const input = e.target.closest('[data-automation-id="multiSelectContainer"] input');
  if (input) showPrompt(input, false);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { closeListbox(); closePrompt(); }
  if (e.key === 'Enter' && e.target.closest('[data-automation-id="multiSelectContainer"]')) showPrompt(e.target, true);
});
})();
"""


@pytest.fixture
async def page():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            # Safety net: anything not aborted by the route dies here instead of reaching the internet.
            proxy={"server": "http://127.0.0.1:9"},
            # Same as jobapp/browser.py (R27): this Mac's MDM kills Chrome when extensions are disabled.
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


async def load(page, name: str, setup_js: str = "") -> None:
    await page.set_content(fixture(name))
    await page.add_script_tag(content=f"window.__OPTIONS = {json.dumps(OPTIONS)};"
                                      f"window.__PROMPTS = {json.dumps(PROMPTS)};" + SHIM_JS)
    if setup_js:
        await page.evaluate(setup_js)


def E(id, label, answer, aliases=(), kind="text"):
    return AnswerEntry(id=id, label=label, answer=answer, aliases=list(aliases), kind=kind)


def by_key(step) -> dict[str, FieldView]:
    return {f.automation_id.split("--", 1)[-1]: f for f in step.fields}


async def value(page, css: str) -> str:
    return await page.eval_on_selector(css, "e => e.value")


async def text(page, css: str) -> str:
    return (await page.inner_text(css)).strip()


# R17: a bare "I agree" carries its section heading and the instructions above it (11_voluntary_disclosures.html).
EXPEDIA_TERMS = ("Terms and Conditions: By checking this box, I consent to my disclosed data being stored and used "
                 "as described above for this application as well as for any future roles in which I am being "
                 "considered. I agree")
NAMES = [E(1, "First name", "Jane", ["first name", "given name", "given names", "given name s"]),
         E(2, "Last name", "Doe", ["last name", "family name", "surname"])]
HEAR = E(3, "How did you hear about us", "Company Career Site", ["how did you hear about us"], "choice")


async def test_reads_fixture_steps_kinds_and_options(page):
    await load(page, "05_my_information.html")
    step = await read_step(page)
    assert step.title == "My Information" and not step.is_review
    f = by_key(step)
    assert set(f) == {"source", "country", "legalName--firstName", "legalName--lastName",
                      "legalName--firstNameLocal", "legalName--lastNameLocal", "preferredCheck", "addressLine1",
                      "city", "postalCode", "phoneType", "countryPhoneCode", "phoneNumber", "extension"}
    assert f["source"] == FieldView("source--source", "How Did You Hear About Us?", "choice", tuple(SOURCES), True, "")
    assert (f["country"].kind, f["country"].value, f["country"].required) == ("choice", "India", True)
    assert f["legalName--firstName"] == FieldView("name--legalName--firstName", "Given Name(s)", "text", (), True,
                                                  "<firstName>")
    assert (f["legalName--firstNameLocal"].required, f["legalName--firstNameLocal"].value) == (False, "")
    assert (f["preferredCheck"].kind, f["preferredCheck"].value) == ("checkbox", "")
    assert (f["addressLine1"].label, f["addressLine1"].required, f["addressLine1"].value) == \
        ("Address Line 1", False, "<addressLine1>")
    assert f["phoneType"].options == ("Business", "Mobile", "Telephone") and f["phoneType"].value == "Mobile"
    assert (f["countryPhoneCode"].kind, f["countryPhoneCode"].value, f["countryPhoneCode"].required) == \
        ("choice", "India (+91)", True)
    assert await page.locator("[data-popper-placement]").count() == 0  # every dropdown closed again
    assert await page.evaluate("window.__nextClicks") == 0

    await load(page, "07_my_experience.html")
    step = await read_step(page)
    f = by_key(step)
    assert step.title == "My Experience"
    assert (f["jobTitle"].kind, f["jobTitle"].required) == ("text", True)
    assert (f["currentlyWorkHere"].kind, f["currentlyWorkHere"].value) == ("checkbox", "true")
    assert (f["startDate"].kind, f["startDate"].label, f["startDate"].value) == ("date", "From", "<month>/<year>")
    assert (f["roleDescription"].kind, f["roleDescription"].value) == ("text", "<role-description>")
    assert f["degree"] == FieldView("education-191--degree", "Degree", "choice", tuple(DEGREES), True, "")
    assert (f["fieldOfStudy"].kind, f["fieldOfStudy"].required, f["fieldOfStudy"].value) == ("choice", False, "")
    assert f["skills"].kind == "multi" and f["skills"].value.count("(Suggested)") == 15
    assert f["attachments"].kind == "file" and f["attachments"].value == "<resume-file-name>"
    assert (f["linkedInAccount"].kind, f["linkedInAccount"].required) == ("text", False)
    assert f["linkedInAccount"].label.startswith("If you would like us to view your LinkedIn profile")

    await load(page, "09_application_questions.html")
    step = await read_step(page)
    assert step.title == "Application Questions" and len(step.fields) == 9
    q = step.fields
    assert q[0].label.startswith("Have you ever worked at Expedia") and not q[0].label.endswith("*")
    assert [x.required for x in q] == [True, False, False, False, True, False, False, True, True]
    assert [x.kind for x in q] == ["choice", "choice", "text", "choice", "choice", "text", "text", "choice", "choice"]
    assert q[3].options == ("Nationally", "Internationally", "No") and q[0].options == ("Yes", "No")
    assert all(x.value == "" for x in q)

    await load(page, "11_voluntary_disclosures.html")
    step = await read_step(page)
    f = by_key(step)
    assert f["gender"] == FieldView("personalInfoPerson--gender", "Gender", "choice", tuple(GENDERS), False, "")
    assert f["acceptTermsAndAgreements"] == FieldView(
        "termsAndConditions--acceptTermsAndAgreements", EXPEDIA_TERMS, "checkbox", (), True, "")

    await load(page, "12_review.html")
    step = await read_step(page)
    assert step.title == "Review" and step.is_review and step.fields == ()


async def test_read_step_skips_honeypot_hidden_and_password_inputs(page):
    hidden = """
    const root = document.querySelector('[data-automation-id="applyFlowMyInfoPage"]');
    root.insertAdjacentHTML('beforeend',
      '<div data-automation-id="formField-ghost" data-fkit-id="x--ghost"><label for="g1">Ghost *</label>' +
      '<input type="text" id="g1" aria-hidden="true" aria-required="true" value=""></div>' +
      '<div data-automation-id="formField-gone" data-fkit-id="x--gone" hidden><label for="g2">Gone</label>' +
      '<input type="text" id="g2" aria-required="true" value=""></div>' +
      '<div data-automation-id="formField-website" data-fkit-id="x--website"><label for="g3">Website</label>' +
      '<input data-automation-id="beecatcher" name="website" type="text" id="g3" value=""></div>');
    """
    await load(page, "05_my_information.html", hidden)
    keys = set(by_key(await read_step(page)))
    assert not keys & {"ghost", "gone", "website"}

    await load(page, "02_create_account.html")
    step = await read_step(page)
    assert step.title == "Create Account"
    assert [f.label for f in step.fields] == ["Email Address", "I have read the Expedia Group Global Staffing Privacy Policy."]
    bank = AnswerBank([E(9, "Enter website", "spam", ["enter website", "website"])])
    out = await fill_step(page, step, bank, no_sleep)
    assert await value(page, '[data-automation-id="beecatcher"]') == ""
    assert await value(page, '[data-automation-id="password"]') == ""
    assert out.filled == ()


async def test_fills_text_and_dropdown_in_fixture(page):
    await load(page, "05_my_information.html")
    step = await read_step(page)
    out = await fill_step(page, step, AnswerBank([*NAMES, HEAR, E(4, "Phone number", "98765 43210", ["phone number"])]),
                          no_sleep)
    assert out.unknown == () and out.unsupported is None
    assert set(out.filled) == {1, 2, 3, 4}
    assert await text(page, "#source--source") == "Company Career Site"
    assert await value(page, "#name--legalName--firstName") == "Jane"
    assert await value(page, "#name--legalName--lastName") == "Doe"
    assert await value(page, "#phoneNumber--phoneNumber") == "9876543210"
    assert await text(page, "#country--country") == "India"  # required, prefilled: untouched
    assert await text(page, "#phoneNumber--phoneType") == "Mobile"
    assert await page.evaluate("window.__nextClicks") == 0
    assert await page.locator("[data-popper-placement]").count() == 0


async def test_my_information_r15_name_case_address_clear_phone_digits(page):
    autofill = """
    const set = (id, v) => { document.getElementById(id).value = v; };
    set('name--legalName--firstName', 'JANE'); set('name--legalName--lastName', 'DOE');
    set('address--addressLine1', 'SENIOR DATA SCIENTIST | PYTHON | SQL'); set('address--city', 'Pune');
    set('phoneNumber--phoneNumber', '+91-98765 43210');
    """
    await load(page, "05_my_information.html", autofill)
    bank = AnswerBank([*NAMES, HEAR, E(5, "Address line 1", "", ["address line 1", "address"]),
                       E(6, "City", "Pune", ["city"]), E(7, "Postal code", "", ["postal code"]),
                       E(8, "Phone number", "", ["phone number"])])
    out = await fill_step(page, await read_step(page), bank, no_sleep)
    assert out.unknown == () and out.unsupported is None
    assert await value(page, "#name--legalName--firstName") == "Jane"  # saved case wins over autofill's
    assert await value(page, "#name--legalName--lastName") == "Doe"
    assert await value(page, "#address--addressLine1") == ""  # resume heading cleared, nothing invented
    assert await value(page, "#address--city") == "Pune"
    assert await value(page, "#address--postalCode") == ""
    assert await value(page, "#phoneNumber--phoneNumber") == "9876543210"  # national digits only
    assert await page.inner_text('[data-automation-id="formField-countryPhoneCode"] [data-automation-id="selectedItemList"]') == "India (+91)"
    assert await page.evaluate("window.__nextClicks") == 0


async def test_my_experience_degree_and_field_of_study_from_bank(page):
    await load(page, "07_my_experience.html")
    bank = AnswerBank([E(1, "Degree", "Bachelors", ["degree"], "choice"),
                       E(2, "Field of study", "Computer Science", ["field of study"], "choice"),
                       E(3, "LinkedIn URL", "https://www.linkedin.com/in/jane", ["linkedin"])])
    out = await fill_step(page, await read_step(page), bank, no_sleep)
    assert out.unknown == () and out.unsupported is None and set(out.filled) == {1, 2, 3}
    assert await text(page, "#education-191--degree") == "Bachelors"
    pills = page.locator('[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItem"]')
    assert await pills.all_inner_texts() == ["Computer Science"]
    assert await value(page, "#socialNetworkAccounts--linkedInAccount") == "https://www.linkedin.com/in/jane"
    assert await value(page, "#workExperience-185--jobTitle") == "<jobTitle>"  # autofill kept
    assert await page.locator("[data-popper-placement]").count() == 0
    assert await page.evaluate("window.__nextClicks") == 0


async def test_field_of_study_without_matching_result(page):
    bank = AnswerBank([E(1, "Degree", "Bachelors", ["degree"], "choice"),
                       E(2, "Field of study", "Computer", ["field of study"], "choice")])  # 5 results, no clear pick
    pills = '[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItem"]'
    # Optional (as on Expedia): left alone, never asked; the rest of the step is filled.
    await load(page, "07_my_experience.html")
    out = await fill_step(page, await read_step(page), bank, no_sleep)
    assert out.unknown == () and out.filled == (1,)
    assert await page.locator(pills).count() == 0
    assert await value(page, "#education-191--fieldOfStudy") == ""  # search text cleared again
    assert await page.locator("[data-popper-placement]").count() == 0

    # Required: asked with the search results, and nothing on the step is filled.
    await load(page, "07_my_experience.html",
               "document.getElementById('education-191--fieldOfStudy').setAttribute('aria-required', 'true')")
    out = await fill_step(page, await read_step(page), bank, no_sleep)
    assert out.unknown == (Question("Field of study", "choice", tuple(PROMPTS["fieldOfStudy"][:5])),)
    assert await text(page, "#education-191--degree") == "Select One"
    assert await value(page, "#education-191--fieldOfStudy") == ""
    assert await page.locator(pills).count() == 0
    assert await page.locator("[data-popper-placement]").count() == 0


async def test_questions_unknown_required_fills_nothing(page):
    await load(page, "09_application_questions.html")
    step = await read_step(page)
    worked, background, eligible, no_ai = (step.fields[i] for i in (0, 4, 7, 8))
    bank = AnswerBank([E(1, worked.label, "No", [], "choice"), E(2, eligible.label, "Yes", [], "choice")])
    out = await fill_step(page, step, bank, no_sleep)
    assert out.filled == () and out.unsupported is None
    assert out.unknown == (Question(background.label, "choice", ("Yes", "No")),
                           Question(no_ai.label, "choice", ("Yes", "No")))
    buttons = await page.locator('[data-automation-id="applyFlowPrimaryQuestionsPage"] button[aria-haspopup="listbox"]').all_inner_texts()
    assert set(buttons) == {"Select One"}
    assert await page.evaluate("window.__nextClicks") == 0

    bank = AnswerBank([E(1, worked.label, "No", [], "choice"), E(2, eligible.label, "Yes", [], "choice"),
                       E(3, background.label, "Yes", [], "choice"), E(4, no_ai.label, "Yes", [], "choice")])
    out = await fill_step(page, step, bank, no_sleep)
    assert out.unknown == () and out.filled == (1, 3, 2, 4)
    buttons = await page.locator('[data-automation-id="applyFlowPrimaryQuestionsPage"] button[aria-haspopup="listbox"]').all_inner_texts()
    assert buttons == ["No", "Select One", "Select One", "Yes", "Yes", "Yes"]  # optional ones untouched
    assert await page.evaluate("window.__nextClicks") == 0


async def test_disclosures_consent_ticked_only_from_saved_answer(page):
    await load(page, "11_voluntary_disclosures.html")
    step = await read_step(page)
    out = await fill_step(page, step, AnswerBank([E(1, "Gender", "Female", ["gender"], "choice")]), no_sleep)
    assert out.unknown == (Question(EXPEDIA_TERMS, "choice", ("Yes", "No")),)
    box = "#termsAndConditions--acceptTermsAndAgreements"
    assert not await page.is_checked(box)
    bank = AnswerBank([E(1, "Gender", "Female", ["gender"], "choice"),
                       E(2, "Terms and Conditions: I agree", "Yes", ["i agree"], "choice"),  # another wording
                       E(3, EXPEDIA_TERMS, "Yes", [], "choice")])
    out = await fill_step(page, step, bank, no_sleep)
    assert out.filled == (3,) and await page.is_checked(box)
    assert await text(page, "#personalInfoPerson--gender") == "Select One"  # optional disclosure untouched
    assert await page.evaluate("window.__nextClicks") == 0
