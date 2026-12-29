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
from jobapp.history import Education, History, Work
from jobapp.models import AnswerEntry
from jobapp.portals.workday import form
from jobapp.portals.workday.apply_page import PlaywrightApplyPage
from jobapp.portals.workday.form import FieldView, FillError, FillOutcome, read_step, fill_step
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
  document.querySelectorAll('[data-popper-placement]').forEach(p => {
    if (!(window.__STICKY_PROMPT && p.querySelector('[data-automation-id="responsiveMonikerPrompt"]'))) p.remove();
  });
  document.querySelectorAll('button[aria-haspopup="listbox"][aria-expanded="true"]').forEach(b => {
    b.removeAttribute('aria-expanded'); b.removeAttribute('aria-controls');
  });
}
function openListbox(btn) {
  if (window.__STICKY_PROMPT && document.querySelector('[data-automation-id="responsiveMonikerPrompt"]')) return;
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
  setTimeout(() => {
    document.body.appendChild(popper);  // options appear after the click
    if (window.__AUTO_PICK_LISTBOX && ul.children.length > 1) {  // a widget that selects on open
      const li = ul.children[1];
      btn.textContent = li.textContent.trim();
      btn.setAttribute('value', li.dataset.value);
    }
  }, 60);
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
  // Word-prefix search, like Workday's server search ("Career Site" finds "Haleon Careers Site");
  // __SEARCH_ALL: every search returns the whole list (a prompt that ignores the text).
  const words = q.split(/\s+/).filter(Boolean);
  const hit = o => words.every(w => o.toLowerCase().split(/[^a-z0-9+]+/).some(x => x.startsWith(w)));
  let items = search ? (window.__SEARCH_ALL ? all : all.filter(hit)) : all.slice(0, 2);
  let title = 'Search Results';
  if (search && !items.length && window.__NO_MATCHES) {
    // Live TIAA: "No matches found" above the whole list, of which only the rows in view are in the page:
    // the ones near the typed text the first time, the first ones after that.
    title = 'No matches found';
    items = window.__noMatches++ ? all.filter(o => o < 'Com') : all.filter(o => o.startsWith('Com'));
  }
  const prompt = el('div', {'data-associated-widget': container.id, 'data-automation-id': 'responsiveMonikerPrompt',
                            'data-automation-type': 'singleSelectPrompt', 'aria-busy': 'true'});
  const popper = el('div', {'data-behavior-click-outside-close': 'topmost', 'data-popper-placement': 'bottom'});
  popper.appendChild(prompt);
  document.body.appendChild(popper);
  setTimeout(() => {
    if (search) {
      const header = el('div', {'data-automation-id': 'multiSelectHeader'});
      header.appendChild(el('div', {'data-automation-id': 'promptTitle', title}, title));
      if (title === 'Search Results') header.appendChild(el('div', {}, '(' + items.length + ')'));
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
    // A widget that selects a unique search result by itself (the probe must notice).
    if (search && window.__AUTO_PICK_PROMPT && items.length) pickPrompt(list.firstChild);
  }, 120);
}
function openGroup(item, label, leaves) {
  const prompt = item.closest('[data-automation-id="responsiveMonikerPrompt"]');
  prompt.innerHTML = '';
  const header = el('div', {'data-automation-id': 'multiSelectHeader'});
  header.appendChild(el('span', {'data-automation-id': 'backButton'}));
  header.appendChild(el('div', {'data-automation-id': 'promptTitle', title: label}, label));
  prompt.appendChild(header);
  const list = el('div', {'data-automation-id': 'activeListContainer', role: 'listbox'});
  leaves.forEach(o => {
    const it = el('div', {'data-automation-id': 'menuItem', role: 'option', 'aria-selected': 'false'});
    const leaf = el('div', {'data-automation-id': 'promptLeafNode'});
    leaf.appendChild(el('div', {'data-automation-id': 'promptOption', 'data-automation-label': o}, o));
    it.appendChild(leaf);
    list.appendChild(it);
  });
  prompt.appendChild(list);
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
  const pill = el('div', {role: 'option', 'data-automation-id': 'selectedItem',
                          'aria-label': label + ', press delete to clear value.'});
  pill.appendChild(el('div', {'data-automation-id': 'DELETE_charm', role: 'presentation', 'aria-hidden': 'true',
                              style: 'display:inline-block;width:12px;height:12px'}));  // an icon, no text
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
  const charm = e.target.closest('[data-automation-id="selectedItemList"] [data-automation-id="DELETE_charm"]');
  if (charm) {
    const container = charm.closest('[data-automation-id="multiSelectContainer"]');
    charm.closest('li').remove();
    container.querySelector('[data-automation-id="promptAriaInstruction"]').textContent = '';
    window.__pillsRemoved = (window.__pillsRemoved || 0) + 1;
    return;
  }
  const item = e.target.closest('[data-automation-id="responsiveMonikerPrompt"] [data-automation-id="menuItem"]');
  if (item) {
    // B1 (dentsu): an option that is a group opens its own list (back arrow, its name as the title)
    const lbl = item.querySelector('[data-automation-id="promptOption"]').dataset.automationLabel;
    const sub = (window.__GROUPS || {})[lbl];
    if (sub) { openGroup(item, lbl, sub); return; }
    pickPrompt(item); return;
  }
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
// Live Verizon 2026-12-14: a prompt that ignores Escape closes on a click outside it (Workday's
// data-behavior-click-outside-close), and while it is open the dropdown next to it cannot open.
document.addEventListener('mousedown', (e) => {
  if (window.__STICKY_PROMPT && !e.target.closest('[data-popper-placement], [data-automation-id="multiSelectContainer"]'))
    closePrompt();
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { closeListbox(); if (!window.__STICKY_PROMPT) closePrompt(); }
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


async def read(page, **kw):
    return await read_step(page, delay=no_sleep, **kw)


def E(id, label, answer, aliases=(), kind="text"):
    return AnswerEntry(id=id, label=label, answer=answer, aliases=list(aliases), kind=kind)


def by_key(step) -> dict[str, FieldView]:
    return {f.automation_id.split("--", 1)[-1]: f for f in step.fields}


async def value(page, css: str) -> str:
    return await page.eval_on_selector(css, "e => e.value")


async def text(page, css: str) -> str:
    return (await page.inner_text(css)).strip()


NAMES = [E(1, "First name", "Jane", ["first name", "given name", "given names", "given name s"]),
         E(2, "Last name", "Doe", ["last name", "family name", "surname"])]
HEAR = E(3, "How did you hear about us", "Company Career Site", ["how did you hear about us"], "choice")


async def test_reads_fixture_steps_kinds_and_options(page):
    await load(page, "05_my_information.html")
    step = await read(page)
    assert step.title == "My Information" and not step.is_review
    f = by_key(step)
    assert set(f) == {"source", "country", "legalName--firstName", "legalName--lastName",
                      "legalName--firstNameLocal", "legalName--lastNameLocal", "preferredCheck", "addressLine1",
                      "city", "postalCode", "phoneType", "countryPhoneCode", "phoneNumber", "extension"}
    assert f["source"] == FieldView("source--source", "How Did You Hear About Us?", "choice", tuple(SOURCES), True, "", "")
    assert (f["country"].kind, f["country"].value, f["country"].required) == ("choice", "India", True)
    assert f["legalName--firstName"] == FieldView("name--legalName--firstName", "Given Name(s)", "text", (), True,
                                                  "<firstName>", "Legal Name")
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
    step = await read(page)
    f = by_key(step)
    assert step.title == "My Experience"
    assert (f["jobTitle"].kind, f["jobTitle"].required) == ("text", True)
    assert (f["currentlyWorkHere"].kind, f["currentlyWorkHere"].value) == ("checkbox", "true")
    assert (f["startDate"].kind, f["startDate"].label, f["startDate"].value) == ("date", "From", "<month>/<year>")
    assert f["startDate"].options == ("month",)  # round 7: MM/YYYY widget (no day box)
    assert (f["roleDescription"].kind, f["roleDescription"].value) == ("text", "<role-description>")
    assert f["degree"] == FieldView("education-191--degree", "Degree", "choice", tuple(DEGREES), True, "", "Education")
    assert (f["fieldOfStudy"].kind, f["fieldOfStudy"].required, f["fieldOfStudy"].value) == ("choice", False, "")
    assert f["skills"].kind == "multi" and f["skills"].value.count("(Suggested)") == 15
    assert f["attachments"].kind == "file" and f["attachments"].value == "<resume-file-name>"
    assert (f["linkedInAccount"].kind, f["linkedInAccount"].required) == ("text", False)
    assert f["linkedInAccount"].label.startswith("If you would like us to view your LinkedIn profile")

    await load(page, "09_application_questions.html")
    step = await read(page)
    assert step.title == "Application Questions" and len(step.fields) == 9
    q = step.fields
    assert q[0].label.startswith("Have you ever worked at Expedia") and not q[0].label.endswith("*")
    assert [x.required for x in q] == [True, False, False, False, True, False, False, True, True]
    assert [x.kind for x in q] == ["choice", "choice", "text", "choice", "choice", "text", "text", "choice", "choice"]
    assert q[3].options == ("Nationally", "Internationally", "No") and q[0].options == ("Yes", "No")
    assert all(x.value == "" for x in q)

    await load(page, "11_voluntary_disclosures.html")
    step = await read(page)
    f = by_key(step)
    assert f["gender"] == FieldView("personalInfoPerson--gender", "Gender", "choice", tuple(GENDERS), False, "",
                                    "Personal Information (Completion is Voluntary)")
    assert f["acceptTermsAndAgreements"] == FieldView(
        "termsAndConditions--acceptTermsAndAgreements", "I agree", "checkbox", (), True, "", "Terms and Conditions")
    assert step.intro.startswith("Expedia Group is committed to fostering an inclusive and diverse workforce.")
    assert step.intro.endswith("for any future roles in which I am being considered.")

    await load(page, "12_review.html")
    step = await read(page)
    assert step.title == "Review" and step.is_review and step.fields == ()


async def test_read_step_skips_honeypot_hidden_and_password_inputs(page):
    hidden = """
    const root = document.querySelector('[data-automation-id="applyFlowMyInfoPage"]');
    root.insertAdjacentHTML('beforeend',
      '<div data-automation-id="formField-gone" data-fkit-id="x--gone" hidden><label for="g2">Gone</label>' +
      '<input type="text" id="g2" aria-required="true" value=""></div>' +
      '<div data-automation-id="formField-website" data-fkit-id="x--website"><label for="g3">Website</label>' +
      '<input data-automation-id="beecatcher" name="website" type="text" id="g3" value=""></div>' +
      // a honeypot without the automation id: name "website" and a "for robots only" label (notes §2)
      '<div data-automation-id="formField-site" data-fkit-id="x--site"><label for="g4">Enter website. This ' +
      'input is for robots only, do not enter if you are human.<abbr>*</abbr></label>' +
      '<input name="website" type="text" id="g4" value=""></div>' +
      // inputs in visually hidden containers (off screen, transparent)
      '<div data-automation-id="formField-off" data-fkit-id="x--off"><label for="g5">Off</label>' +
      '<div style="position:absolute;left:-10000px"><input type="text" id="g5" value=""></div></div>' +
      '<div data-automation-id="formField-clear" data-fkit-id="x--clear"><label for="g6">Clear</label>' +
      '<div style="opacity:0"><input type="text" id="g6" value=""></div></div>');
    """
    await load(page, "05_my_information.html", hidden)
    keys = set(by_key(await read(page)))
    assert not keys & {"gone", "website", "site", "off", "clear"}

    await load(page, "02_create_account.html")
    step = await read(page)
    assert step.title == "Create Account"
    assert [f.label for f in step.fields] == ["Email Address", "I have read the Expedia Group Global Staffing Privacy Policy."]
    bank = AnswerBank([E(9, "Enter website", "spam", ["enter website", "website"])])
    out = await fill_step(page, step, bank, no_sleep)
    assert await value(page, '[data-automation-id="beecatcher"]') == ""
    assert await value(page, '[data-automation-id="password"]') == ""
    assert out.filled == ()


async def test_required_field_read_step_cannot_use_stops_fill(page):
    extra = """
    const root = document.querySelector('[data-automation-id="applyFlowMyInfoPage"]');
    root.insertAdjacentHTML('beforeend',
      // a radio group: supported since round 3 (Haleon), read as a choice
      '<div data-automation-id="formField-shift" data-fkit-id="x--shift"><fieldset><legend>Preferred shift' +
      '<abbr>*</abbr></legend><input type="radio" name="shift" id="r1"><label for="r1">Day</label>' +
      '<input type="radio" name="shift" id="r2"><label for="r2">Night</label></fieldset></div>' +
      // a required checkbox whose input is display:none behind a styled box
      '<div data-automation-id="formField-styled" data-fkit-id="x--styled"><label for="c1">I agree' +
      '<abbr>*</abbr></label><input type="checkbox" id="c1" aria-required="true" style="display:none">' +
      '<span role="presentation"></span></div>' +
      // a radio without a required mark: an optional choice, left alone
      '<div data-automation-id="formField-misc" data-fkit-id="x--misc"><label>Misc</label>' +
      '<input type="radio" name="misc"></div>');
    """
    await load(page, "05_my_information.html", extra)
    step = await read(page)
    f = by_key(step)
    assert (f["shift"].kind, f["shift"].label, f["shift"].required, f["shift"].options) == \
        ("choice", "Preferred shift", True, ("Day", "Night"))
    assert (f["styled"].kind, f["styled"].required) == ("unsupported", True)
    assert (f["misc"].kind, f["misc"].required) == ("choice", False)
    out = await fill_step(page, step, AnswerBank([*NAMES, HEAR]), no_sleep)
    assert out.unsupported == "'I agree' is a required field of an unsupported type" and out.filled == ()
    assert await value(page, "#name--legalName--firstName") == "<firstName>"  # nothing written
    assert await text(page, "#source--source") == "Select One"


async def test_text_read_and_write_target_the_same_control(page):
    extra = """
    const root = document.querySelector('[data-automation-id="applyFlowMyInfoPage"]');
    root.insertAdjacentHTML('beforeend',
      '<div data-automation-id="formField-both" data-fkit-id="x--both"><label for="t1">Tell us more' +
      '<abbr>*</abbr></label><input type="text" id="t0" hidden value="">' +
      '<input type="text" id="t1" aria-required="true" value=""><textarea id="t2"></textarea></div>');
    """
    await load(page, "05_my_information.html", extra)
    step = await read(page)
    assert by_key(step)["both"].kind == "text"
    bank = AnswerBank([*NAMES, HEAR, E(7, "Tell us more", "Hello there", ["tell us more"]),
                       E(4, "Phone number", "98765 43210", ["phone number"])])
    out = await fill_step(page, step, bank, no_sleep)
    assert out.unsupported is None and 7 in out.filled
    assert await value(page, "#t2") == "Hello there"  # the first shown textarea, as read
    assert await value(page, "#t1") == "" and await value(page, "#t0") == ""


async def test_prompt_choosing_the_wanted_value_by_itself_is_accepted(page):
    # A prompt that selects the unique search result by itself on Enter (round 5: accepted when wanted)
    await load(page, "07_my_experience.html", "window.__AUTO_PICK_PROMPT = true")
    bank = AnswerBank([E(1, "Degree", "Bachelors", ["degree"], "choice"),
                       E(2, "Field of study", "Biology", ["field of study"], "choice")])
    out = await fill_step(page, await read(page), bank, no_sleep)
    assert out.unsupported is None and out.unknown == () and set(out.filled) == {1, 2}
    pills = page.locator('[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItemList"] '
                         '[data-automation-id="promptOption"]')
    assert await pills.evaluate_all("els => els.map(e => e.dataset.automationLabel)") == ["Biology"]
    assert await text(page, "#education-191--degree") == "Bachelors"

    # A dropdown that selects an option when opened: read_step refuses the step
    await load(page, "09_application_questions.html", "window.__AUTO_PICK_LISTBOX = true")
    with pytest.raises(FillError, match="Reading options changed"):
        await read(page)


async def test_fills_text_and_dropdown_in_fixture(page):
    await load(page, "05_my_information.html")
    step = await read(page)
    out = await fill_step(page, step, AnswerBank([*NAMES, HEAR, E(4, "Phone number", "98765 43210", ["phone number"])]),
                          no_sleep)
    assert out.unknown == () and out.unsupported is None
    assert set(out.filled) == {1, 2, 4}  # source by owner decision B (round 3), not the bank entry 3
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
    out = await fill_step(page, await read(page), bank, no_sleep)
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
    out = await fill_step(page, await read(page), bank, no_sleep)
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
    out = await fill_step(page, await read(page), bank, no_sleep)
    assert out.unknown == () and out.filled == (1,)
    assert await page.locator(pills).count() == 0
    assert await value(page, "#education-191--fieldOfStudy") == ""  # search text cleared again
    assert await page.locator("[data-popper-placement]").count() == 0

    # Required: asked with the search results, and nothing on the step is filled.
    await load(page, "07_my_experience.html",
               "document.getElementById('education-191--fieldOfStudy').setAttribute('aria-required', 'true')")
    out = await fill_step(page, await read(page), bank, no_sleep)
    assert out.unknown == (Question("Field of study", "choice", tuple(PROMPTS["fieldOfStudy"][:5])),)
    assert await text(page, "#education-191--degree") == "Select One"
    assert await value(page, "#education-191--fieldOfStudy") == ""
    assert await page.locator(pills).count() == 0
    assert await page.locator("[data-popper-placement]").count() == 0


async def test_questions_unknown_required_fills_nothing(page):
    await load(page, "09_application_questions.html")
    step = await read(page)
    worked, background, eligible, no_ai = (step.fields[i] for i in (0, 4, 7, 8))
    bank = AnswerBank([E(1, worked.label, "No", [], "choice"), E(2, eligible.label, "Yes", [], "choice"),
                       E(5, background.label, "Yes", [], "choice"), E(6, no_ai.label, "Yes", [], "choice")])
    out = await fill_step(page, step, bank, no_sleep, company="Expedia")
    assert out.filled == () and out.unsupported is None
    # consent items: asked with the company and step, not answered by their bare wording
    background_q, no_ai_q = (f"Expedia — Application Questions — {x.label}" for x in (background, no_ai))
    assert out.unknown == (Question(background_q, "choice", ("Yes", "No")),
                           Question(no_ai_q, "choice", ("Yes", "No")))
    buttons = await page.locator('[data-automation-id="applyFlowPrimaryQuestionsPage"] button[aria-haspopup="listbox"]').all_inner_texts()
    assert set(buttons) == {"Select One"}
    assert await page.evaluate("window.__nextClicks") == 0

    bank = AnswerBank([E(1, worked.label, "No", [], "choice"), E(2, eligible.label, "Yes", [], "choice"),
                       E(3, background_q, "Yes", [], "choice"), E(4, no_ai_q, "Yes", [], "choice")])
    out = await fill_step(page, step, bank, no_sleep, company="Expedia")
    assert out.unknown == () and out.filled == (1, 3, 2, 4)
    buttons = await page.locator('[data-automation-id="applyFlowPrimaryQuestionsPage"] button[aria-haspopup="listbox"]').all_inner_texts()
    assert buttons == ["No", "Select One", "Select One", "Yes", "Yes", "Yes"]  # optional ones untouched
    assert await page.evaluate("window.__nextClicks") == 0


async def test_disclosures_consent_ticked_only_from_saved_answer(page):
    await load(page, "11_voluntary_disclosures.html")
    step = await read(page, company="Expedia")
    assert step.company == "Expedia"
    out = await fill_step(page, step, AnswerBank([E(1, "Gender", "Female", ["gender"], "choice")]), no_sleep)
    (q,) = out.unknown
    assert q.options == ("Yes", "No") and len(q.text) <= 1500
    # what the owner sees: the company, the step, what the box refers to, and the box itself
    assert q.text.startswith("Expedia — Voluntary Disclosures — Expedia Group is committed to fostering")
    assert q.text.endswith(" — Terms and Conditions — I agree")
    box = "#termsAndConditions--acceptTermsAndAgreements"
    assert not await page.is_checked(box)
    # the same box for another company is not answered by Expedia's answer
    bank = AnswerBank([E(1, "Gender", "Female", ["gender"], "choice"),
                       E(2, "Terms and Conditions: I agree", "Yes", ["i agree"], "choice"),  # another wording
                       E(3, q.text, "Yes", [], "choice")])
    other = await fill_step(page, step, bank, no_sleep, company="Globex")
    assert other.filled == () and other.unknown[0].text.startswith("Globex — Voluntary Disclosures")
    assert not await page.is_checked(box)
    out = await fill_step(page, step, bank, no_sleep)  # company from read_step
    assert out.filled == (3,) and await page.is_checked(box)
    assert await text(page, "#personalInfoPerson--gender") == "Select One"  # optional disclosure untouched
    assert await page.evaluate("window.__nextClicks") == 0


# --- Round 3 (Haleon, no DOM yet): radio groups and every required-marker shape ---

def my_info(fields_html: str) -> str:
    return ('<html><body><main><div data-automation-id="applyFlowPage"><h3 tabindex="-1">My Information</h3>'
            f'<div data-automation-id="applyFlowMyInfoPage">{fields_html}</div>'
            '<div data-automation-id="pageFooter"><button data-automation-id="pageFooterNextButton">Save and Continue'
            '</button></div></div></main></body></html>')


def radios(name: str, *labels: str, required_attr: bool = False) -> str:
    req = " required" if required_attr else ""
    return "".join(f'<div><input type="radio" id="{name}-{i}" name="{name}" value="{i}"{req}>'
                   f'<label for="{name}-{i}">{lab}</label></div>' for i, lab in enumerate(labels))


ROUND3_FIELDS = (
    # a: label with a span "*"
    '<div data-automation-id="formField-postalCode"><label for="p1"><span>Postal Code</span><span>*</span></label>'
    '<input type="text" id="p1" value=""></div>'
    # b: label text ending in "*"
    '<div data-automation-id="formField-city"><label for="c1">City *</label><input type="text" id="c1" value=""></div>'
    # c: `required` attribute only
    '<div data-automation-id="formField-addressLine1"><label for="a1">Address Line 1</label>'
    '<input type="text" id="a1" value="" required></div>'
    # d: aria-required only
    '<div data-automation-id="formField-extension"><label for="e1">Phone Extension</label>'
    '<input type="text" id="e1" value="" aria-required="true"></div>'
    # e: radio group in a fieldset, legend with abbr "*"
    '<div data-automation-id="formField-candidateIsPreviousWorker"><fieldset><legend>'
    'Have you worked for Haleon in the past?<abbr title="required">*</abbr></legend>'
    + radios("prev", "Yes", "No") + '</fieldset></div>'
    # f: role=radiogroup with aria-required and aria-labelledby, no legend
    '<div data-automation-id="formField-relocate"><span id="rl">Open to relocation?</span>'
    '<div role="radiogroup" aria-labelledby="rl" aria-required="true">' + radios("rel", "Yes", "No") + '</div></div>'
    # g: radios with the `required` attribute, label element (not for a radio) as the question
    '<div data-automation-id="formField-shift"><label>Night shifts OK?</label>' + radios("sh", "Yes", "No", required_attr=True)
    + '</div>'
    # h: optional radio group (no marker): left alone by R15 (d)
    '<div data-automation-id="formField-newsletter"><fieldset><legend>Newsletter?</legend>'
    + radios("nl", "Yes", "No") + '</fieldset></div>'
)


async def test_round3_required_markers_and_radio_groups(page):
    await page.set_content(my_info(ROUND3_FIELDS))
    step = await read(page)
    f = {v.automation_id: v for v in step.fields}
    assert (f["postalCode"].label, f["postalCode"].required) == ("Postal Code", True)
    assert (f["city"].label, f["city"].required) == ("City", True)
    assert f["addressLine1"].required and f["extension"].required
    prev = f["candidateIsPreviousWorker"]
    assert (prev.kind, prev.options, prev.required, prev.value, prev.label) == \
        ("choice", ("Yes", "No"), True, "", "Have you worked for Haleon in the past?")
    assert (f["relocate"].label, f["relocate"].kind, f["relocate"].required, f["relocate"].options) == \
        ("Open to relocation?", "choice", True, ("Yes", "No"))
    assert (f["shift"].label, f["shift"].required) == ("Night shifts OK?", True)
    assert (f["newsletter"].kind, f["newsletter"].required, f["newsletter"].options) == ("choice", False, ("Yes", "No"))


async def test_round3_radio_filled_by_clicking_the_option(page):
    await page.set_content(my_info(ROUND3_FIELDS))
    step = await read(page, company="Haleon")
    prev_entry = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    bank = AnswerBank([prev_entry, E(71, "Postal code", "411001", ["postal code"]), E(72, "City", "Pune", ["city"]),
                       E(73, "Address line 1", "1 Main St", ["address line 1"]),
                       E(74, "Phone extension", "12", ["phone extension"]),
                       E(75, "Open to relocation", "Yes", ["open to relocation"], "choice"),
                       E(76, "Night shifts OK", "No", ["night shifts ok"], "choice")])
    out = await fill_step(page, step, bank, no_sleep, company="Haleon")
    assert out.unknown == () and out.unsupported is None, out
    assert await page.is_checked("#prev-1") and not await page.is_checked("#prev-0")
    assert await page.is_checked("#rel-0") and await page.is_checked("#sh-1")
    assert not await page.is_checked("#nl-0") and not await page.is_checked("#nl-1")  # optional: untouched
    assert 70 in out.filled



# --- Round 5 (live Haleon): the source prompt picks its single hit on Enter ---

HALEON_SOURCES = ["Haleon Careers Site", "Agency Referral", "Employee Referral"]


async def haleon(page, extra: str = "") -> None:
    await load(page, "16_haleon_my_information_source.html",
               f"window.__PROMPTS.source = {json.dumps(HALEON_SOURCES)}; window.__AUTO_PICK_PROMPT = true;"
               "document.getElementById('name--legalName--firstName').value = 'JANE';" + extra)


async def source_pills(page) -> list[str]:
    return await page.locator('[data-automation-id="formField-source"] [data-automation-id="selectedItemList"] '
                              '[data-automation-id="promptOption"]').evaluate_all(
        "els => els.map(e => e.getAttribute('data-automation-label'))")


async def test_haleon_auto_chosen_source_is_accepted_and_the_step_filled(page):
    await haleon(page)
    step = await read(page, company="Haleon")
    f = by_key(step)
    assert (f["source"].kind, f["source"].required) == ("choice", True)
    assert (f["candidateIsPreviousWorker"].options, f["candidateIsPreviousWorker"].required) == (("Yes", "No"), True)
    prev = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    out = await fill_step(page, step, AnswerBank([*NAMES, prev]), no_sleep, company="Haleon")
    assert out.unsupported is None and out.unknown == (), out
    assert await source_pills(page) == ["Haleon Careers Site"]
    assert await value(page, "#name--legalName--firstName") == "Jane"
    assert await page.is_checked('input[name="candidateIsPreviousWorker"][value="false"]')
    assert set(out.filled) == {1, 70}


async def test_haleon_wrong_auto_choice_is_removed_and_asked(page):
    await haleon(page, "window.__PROMPTS.source = ['Agency Referral']; window.__SEARCH_ALL = true;")
    prev = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([*NAMES, prev]), no_sleep,
                          company="Haleon")
    assert out.unsupported is None and [q.text for q in out.unknown] == ["How did you hear about us"]
    assert await source_pills(page) == [] and await page.evaluate("window.__pillsRemoved") >= 1
    assert await value(page, "#name--legalName--firstName") == "JANE"  # nothing filled
    assert not await page.is_checked('input[name="candidateIsPreviousWorker"][value="false"]')
    assert await page.evaluate("window.__nextClicks") == 0


# --- Round 6 (live Haleon check 8): React-controlled radios ---

# Haleon's radios (32-1796499053.html): inputs with ids, value true/false, aria-checked kept in sync by
# React, labels label[for=id]. A direct click on the input did not register there.
REACT_RADIO_JS = """
(mode) => {
  window.__radioClicks = {label: 0, input: 0, key: 0};
  let via = '';
  document.querySelectorAll('[data-automation-id="formField-prev"] label[for]').forEach(l =>
    l.addEventListener('click', () => { via = 'label'; window.__radioClicks.label++; }, true));
  document.querySelectorAll('[data-automation-id="formField-prev"] input[type=radio]').forEach(r => {
    r.addEventListener('keydown', e => { if (e.key === ' ') via = 'key'; }, true);
    r.addEventListener('click', e => {
      const how = via || 'input';
      via = '';
      if (how === 'input') window.__radioClicks.input++;
      if (how === 'key') window.__radioClicks.key++;
      const ok = how === mode;  // 'never': nothing registers
      if (!ok) { e.preventDefault(); return; }  // React re-renders the old state: the click is lost
      document.querySelectorAll('input[name="prev"]').forEach(x =>
        x.setAttribute('aria-checked', String(x === r)));
    });
  });
}
"""

HALEON_RADIO = ('<div data-automation-id="formField-prev"><fieldset><legend><label id="rl1"><span>'
                'Have you worked for Haleon in the past?<abbr aria-hidden="true">*</abbr></span></label></legend>'
                '<div name="prev" aria-labelledby="rl1" aria-required="true">'
                '<div><input id="zmnw4" name="prev" type="radio" aria-checked="false" value="true">'
                '<label for="zmnw4">Yes</label></div>'
                '<div><input id="zmnw5" name="prev" type="radio" aria-checked="false" value="false">'
                '<label for="zmnw5">No</label></div></div></fieldset></div>')
PREV_NO = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")


@pytest.mark.parametrize("mode", ["label", "key"])
async def test_react_radio_registers_via_label_or_space(page, mode):
    await page.set_content(my_info(HALEON_RADIO))
    await page.evaluate(REACT_RADIO_JS, mode)
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([PREV_NO]), no_sleep, company="Haleon")
    assert out.unsupported is None and out.unknown == () and out.filled == (70,), out
    assert await page.is_checked("#zmnw5") and await page.get_attribute("#zmnw5", "aria-checked") == "true"
    clicks = await page.evaluate("window.__radioClicks")
    assert clicks["input"] == 0  # the bare input is never clicked first
    assert clicks["label"] >= 1 and (mode == "label") == (clicks["key"] == 0)


async def test_radio_that_never_registers_is_unsupported(page):
    await page.set_content(my_info(HALEON_RADIO))
    await page.evaluate(REACT_RADIO_JS, "never")
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([PREV_NO]), no_sleep, company="Haleon")
    assert out.unsupported == "'No' did not stay chosen in 'Have you worked for Haleon in the past?'"


# --- Round 7 (review): radio label lookup in the field first; fall back to the input ---

async def test_radio_label_is_looked_up_inside_the_field_first(page):
    decoy = ('<div id="decoy"><label for="zmnw5" onclick="window.__decoy = true; event.preventDefault()">'
             'No (elsewhere)</label></div>')
    await page.set_content(my_info(decoy + HALEON_RADIO))
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([PREV_NO]), no_sleep, company="Haleon")
    assert out.unsupported is None and await page.is_checked("#zmnw5")
    assert await page.evaluate("window.__decoy") is None


async def test_radio_whose_label_cannot_be_clicked_falls_back_to_the_input(page):
    await page.set_content(my_info(HALEON_RADIO.replace('<label for="zmnw5">No</label>',
                                                        '<label for="zmnw5" style="display:none">No</label>'
                                                        '<span>No</span>')))
    await page.evaluate("""() => { const l = document.querySelector('label[for="zmnw5"]');
        l.style.display = ''; l.style.pointerEvents = 'none'; l.style.position = 'absolute';
        const cover = document.createElement('div');
        cover.style.cssText = 'position:fixed;inset:0;z-index:9;pointer-events:none';
        document.body.appendChild(cover); }""")
    # the label is shown but lies under nothing clickable: make its click fail by detaching it on click
    await page.evaluate("""() => { const l = document.querySelector('label[for="zmnw5"]');
        l.style.width = '0px'; l.style.height = '0px'; l.style.overflow = 'hidden'; }""")
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([PREV_NO]), no_sleep, company="Haleon")
    assert out.unsupported is None and await page.is_checked("#zmnw5")


# --- Round 8 (live Haleon): Workday's segmented date spinbuttons ---

# React-like spinbuttons over fixture 18: the display div covers its input (a click on the input hits the
# display); fill() is reverted (React keeps its own state); only keyboard digits typed while the input has
# focus count. `advance`: after 2 month digits focus moves to the year by itself; otherwise only
# ArrowRight / Tab moves it. The calendar icon records any click.
SPIN_JS = """
(advance) => {
  window.__calendarClicks = 0;
  document.querySelectorAll('[data-automation-id="dateIcon"]').forEach(i => i.addEventListener('click', () => window.__calendarClicks++));
  document.querySelectorAll('[data-automation-id="dateInputWrapper"]').forEach(wrap => {
  const hidden = document.getElementById(wrap.getAttribute('aria-labelledby'));
  const secs = [...wrap.querySelectorAll('input[role="spinbutton"]')];
  const width = {Month: 2, Day: 2, Year: 4};
  const state = new Map(secs.map(i => [i, '']));
  const kind = i => i.getAttribute('aria-label');
  const render = () => {
    secs.forEach(i => { i.value = state.get(i); i.setAttribute('aria-valuetext', state.get(i) || (kind(i) === 'Year' ? 'YYYY' : 'MM')); });
    hidden.textContent = 'current value is ' + secs.map(i => state.get(i) || (kind(i) === 'Year' ? 'YYYY' : 'MM')).join('/');
  };
  secs.forEach((input, n) => {
    const sec = input.parentElement;
    sec.style.position = 'relative';
    const display = sec.querySelector('[data-automation-id$="-display"]');
    display.style.cssText = 'position:absolute;inset:0;background:#fff;z-index:2';
    input.style.cssText = 'width:60px';
    display.addEventListener('click', () => input.focus());
    input.addEventListener('input', () => render());  // fill(): React puts its own value back
    input.addEventListener('keydown', (e) => {
      const next = secs[n + 1];
      if (/^[0-9]$/.test(e.key)) {
        e.preventDefault();
        let v = state.get(input);
        v = v.length >= width[kind(input)] ? e.key : v + e.key;
        state.set(input, v);
        render();
        if (advance && next && v.length === width[kind(input)]) next.focus();
      } else if ((e.key === 'ArrowRight' || e.key === 'Tab') && next) {
        e.preventDefault();
        next.focus();
      } else if (e.key === 'Backspace' || e.key === 'Delete') {
        e.preventDefault();
        state.set(input, '');
        render();
      }
    });
  });
  });
}
"""

WX_FROM_ENTRY = E(41, "Work Experience — From", "7 July 2023", [])


@pytest.mark.parametrize("advance", [True, False])
async def test_segmented_month_year_spinbuttons_are_typed(page, advance):
    await page.set_content(fixture("18_haleon_date_month_year.html"))
    await page.evaluate(SPIN_JS, advance)
    step = await read(page, company="Haleon")
    [f] = step.fields
    assert (f.kind, f.options, f.label, f.required) == ("date", ("month",), "From", True)
    out = await fill_step(page, step, AnswerBank([WX_FROM_ENTRY]), no_sleep, company="Haleon")
    assert out.unsupported is None and out.unknown == () and out.filled == (41,), out
    assert await value(page, '[data-automation-id="dateSectionMonth-input"]') == "07"
    assert await value(page, '[data-automation-id="dateSectionYear-input"]') == "2023"
    assert await page.inner_text('[id^="hiddenDateValueId-"]') == "current value is 07/2023"
    assert await page.evaluate("window.__calendarClicks") == 0


async def test_segmented_date_that_never_takes_is_unsupported(page):
    await page.set_content(fixture("18_haleon_date_month_year.html"))
    await page.evaluate(SPIN_JS, True)
    await page.evaluate("""() => document.querySelectorAll('input[role="spinbutton"]').forEach(i =>
        i.addEventListener('keydown', e => { e.stopImmediatePropagation(); e.preventDefault(); }, true))""")
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([WX_FROM_ENTRY]), no_sleep,
                          company="Haleon")
    assert out.unsupported == "Could not set the date in 'From'"
    assert await page.evaluate("window.__calendarClicks") == 0


async def test_full_date_spinbuttons_are_typed_in_the_widgets_own_order(page):
    # A DD/MM/YYYY widget (unobserved): a Day section is inserted before Month; the order is read from the DOM.
    await page.set_content(fixture("18_haleon_date_month_year.html"))
    await page.evaluate("""() => {
        const month = document.querySelector('[id$="-dateSectionMonth"]');
        const day = month.cloneNode(true);
        day.id = day.id.replace('Month', 'Day');
        day.querySelector('[data-automation-id$="-display"]').setAttribute('data-automation-id', 'dateSectionDay-display');
        const input = day.querySelector('input');
        input.setAttribute('data-automation-id', 'dateSectionDay-input');
        input.setAttribute('aria-label', 'Day');
        input.setAttribute('aria-valuemax', '31');
        month.before(day);
    }""")
    await page.evaluate(SPIN_JS, True)
    step = await read(page, company="Haleon")
    [f] = step.fields
    assert f.options == ("date",)
    out = await fill_step(page, step, AnswerBank([E(41, "Work Experience — From", "8 July 2023", [])]),
                          no_sleep, company="Haleon")
    assert out.unsupported is None and out.filled == (41,), out
    assert [await value(page, f'[data-automation-id="dateSection{p}-input"]') for p in ("Day", "Month", "Year")] \
        == ["08", "07", "2023"]


# --- Round 9 (live Haleon): a draft resumed past Autofill has an empty, required Resume/CV field ---

# Workday's upload, faked over fixture 19: each file chosen on a field's file-upload-input-ref is POSTed
# (routed by the test), then listed in that field by name. `show` false: the upload never shows up.
UPLOAD_JS = """
(show) => document.addEventListener('change', async (e) => {
  const input = e.target.closest('input[data-automation-id="file-upload-input-ref"]');
  if (!input) return;
  const box = input.closest('[data-automation-id="attachments-FileUpload"]');
  for (const file of input.files) {
    await fetch('https://upload.test/upload', {method: 'POST', body: file});
    if (!show) continue;
    const item = document.createElement('div');
    item.setAttribute('data-automation-id', 'file-upload-item-name');
    item.textContent = file.name;
    box.appendChild(item);
  }
})
"""

COVER_LETTER_JS = """() => {
  const group = document.querySelector('[aria-labelledby="Resume/CV-section"]');
  const other = group.cloneNode(true);
  other.setAttribute('aria-labelledby', 'Cover Letter-section');
  other.querySelector('h4').id = 'Cover Letter-section';
  other.querySelector('h4').textContent = 'Cover Letter';
  other.querySelector('[data-fkit-id="resumeAttachments--null"]').setAttribute('data-fkit-id', 'coverLetter--null');
  other.querySelector('[data-fkit-id="resumeAttachments--attachments"]').setAttribute('data-fkit-id', 'coverLetter--attachments');
  other.querySelector('label span').firstChild.textContent = 'Cover Letter';
  other.querySelector('label').id = 'label106';
  other.querySelector('button').id = 'coverLetter--attachments';
  group.after(other);
}"""


@pytest.fixture
def cv(tmp_path):
    p = tmp_path / "Resume.pdf"
    p.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 40 + b"\n%%EOF\n")
    return p


async def uploads_to(page) -> list[bytes]:
    posts: list[bytes] = []

    async def handle(route):
        posts.append(route.request.post_data_buffer)
        await route.fulfill(status=200, body="{}", headers={"Access-Control-Allow-Origin": "*"})
    await page.route("https://upload.test/**", handle)
    return posts


async def test_empty_resume_cv_field_gets_the_resume_byte_for_byte(page, cv):
    posts = await uploads_to(page)
    await page.set_content(fixture("19_haleon_resume_cv_empty.html"))
    await page.evaluate(UPLOAD_JS, True)
    step = await read(page, company="Haleon")
    [f] = step.fields
    assert (f.automation_id, f.kind, f.label, f.required, f.value, f.section) == (
        "resumeAttachments--attachments", "file", "Upload a file (5MB max)", True, "", "Resume/CV")
    out = await fill_step(page, step, AnswerBank([]), no_sleep, company="Haleon", resume=str(cv))
    assert out == FillOutcome((), (), None), out
    assert posts == [cv.read_bytes()]
    assert await page.locator('[data-automation-id="file-upload-item-name"]').all_inner_texts() == ["Resume.pdf"]


async def test_another_required_file_field_is_unsupported_and_nothing_is_uploaded(page, cv):
    posts = await uploads_to(page)
    await page.set_content(fixture("19_haleon_resume_cv_empty.html"))
    await page.evaluate(UPLOAD_JS, True)
    await page.evaluate(COVER_LETTER_JS)
    step = await read(page, company="Haleon")
    assert [(f.automation_id, f.label, f.section) for f in step.fields] == [
        ("resumeAttachments--attachments", "Upload a file (5MB max)", "Resume/CV"),
        ("coverLetter--attachments", "Cover Letter", "Cover Letter")]
    out = await fill_step(page, step, AnswerBank([]), no_sleep, company="Haleon", resume=str(cv))
    assert out.unsupported == "Haleon asks for another file: 'Cover Letter'"
    assert posts == []
    assert await page.locator('[data-automation-id="file-upload-item-name"]').count() == 0


async def test_resume_that_never_shows_as_attached_is_unsupported(page, cv, monkeypatch):
    monkeypatch.setattr(form, "ATTACH_TIMEOUT_S", 1.0)
    posts = await uploads_to(page)
    await page.set_content(fixture("19_haleon_resume_cv_empty.html"))
    await page.evaluate(UPLOAD_JS, False)
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([]), no_sleep, company="Haleon",
                          resume=str(cv))
    assert out.unsupported == "Could not attach the resume"
    assert posts == [cv.read_bytes()]  # one try, one file



# Round 10: the attached item's loading dots stay for `ms` (never when < 0) after its name shows.
LOADING_DOTS_JS = """
(ms) => document.addEventListener('change', (e) => {
  if (!e.target.closest('input[data-automation-id="file-upload-input-ref"]')) return;
  setTimeout(() => {
    const item = document.createElement('div');
    item.setAttribute('data-automation-id', 'file-upload-item');
    item.innerHTML = '<div data-automation-id="file-loading-dots"><div></div></div>';
    document.querySelector('[data-automation-id="attachments-FileUpload"]').appendChild(item);
    if (ms >= 0) setTimeout(() => item.querySelector('[data-automation-id="file-loading-dots"]').remove(), ms);
  }, 0);
}, true)
"""


async def test_attach_returns_only_after_the_upload_finishes(page, cv):
    await uploads_to(page)
    await page.set_content(fixture("19_haleon_resume_cv_empty.html"))
    await page.evaluate(LOADING_DOTS_JS, 1500)
    await page.evaluate(UPLOAD_JS, True)
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([]), no_sleep, company="Haleon",
                          resume=str(cv))
    assert out == FillOutcome((), (), None), out
    assert await page.locator('[data-automation-id="file-loading-dots"]').count() == 0


async def test_attach_whose_upload_never_finishes_is_unsupported(page, cv, monkeypatch):
    monkeypatch.setattr(form, "ATTACH_TIMEOUT_S", 2.0)
    await uploads_to(page)
    await page.set_content(fixture("19_haleon_resume_cv_empty.html"))
    await page.evaluate(LOADING_DOTS_JS, -1)
    await page.evaluate(UPLOAD_JS, True)
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank([]), no_sleep, company="Haleon",
                          resume=str(cv))
    assert out.unsupported == "The resume upload did not finish"



# --- Round 11 (owner decision 2026-12-08): the current job, Work Experience 1 ---

# Fixture 20 + the spinbutton fake: ticking "I currently work here" removes "To" (as Workday does), unless
# `hide_to` is false. Keystrokes into To are counted.
CURRENT_JOB_JS = """
(hideTo) => {
  window.__toKeys = 0;
  const to = document.querySelector('[data-automation-id="formField-endDate"]');
  to.addEventListener('keydown', () => window.__toKeys++, true);
  const box = document.getElementById('workExperience-1--currentlyWorkHere');
  box.addEventListener('change', () => {
    box.setAttribute('aria-checked', String(box.checked));
    if (box.checked && hideTo) to.remove();
  });
}
"""
WX_BANK = [E(61, "Work Experience \u2014 I currently work here", "Yes", []), E(62, "Work Experience \u2014 From", "07/2023", []),
           E(63, "Work Experience \u2014 To", "12/2026", [])]


async def current_job_page(page, hide_to=True):
    await page.set_content(fixture("20_haleon_currently_work_here.html"))
    await page.evaluate(SPIN_JS, True)
    await page.evaluate(CURRENT_JOB_JS, hide_to)


async def test_current_job_is_ticked_and_to_is_never_filled(page):
    await current_job_page(page)
    step = await read(page, company="Haleon")
    assert [(f.automation_id, f.kind, f.label, f.required, f.value) for f in step.fields] == [
        ("workExperience-1--currentlyWorkHere", "checkbox", "I currently work here", False, ""),
        ("workExperience-1--startDate", "date", "From", True, ""),
        ("workExperience-1--endDate", "date", "To", True, "")]
    out = await fill_step(page, step, AnswerBank(WX_BANK), no_sleep, company="Haleon")
    assert out == FillOutcome((61, 62), (), None, reread=True), out
    assert await page.is_checked("#workExperience-1--currentlyWorkHere")
    again = await read(page, company="Haleon")
    assert [f.automation_id for f in again.fields] == ["workExperience-1--currentlyWorkHere", "workExperience-1--startDate"]
    assert await fill_step(page, again, AnswerBank(WX_BANK), no_sleep, company="Haleon") == FillOutcome((), (), None)
    assert await value(page, '[data-automation-id="dateSectionYear-input"]') == "2023"
    assert await page.evaluate("window.__toKeys") == 0


async def test_to_still_shown_after_the_tick_is_asked(page):
    await current_job_page(page, hide_to=False)
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank(WX_BANK), no_sleep, company="Haleon")
    assert out.reread
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank(WX_BANK), no_sleep, company="Haleon")
    assert out == FillOutcome((), (Question("Work Experience \u2014 To", "date", ("month",)),), None)
    assert await page.evaluate("window.__toKeys") == 0


async def test_not_current_leaves_the_box_and_fills_to(page):
    await current_job_page(page)
    bank = [E(61, "Work Experience \u2014 I currently work here", "No", []), *WX_BANK[1:]]
    out = await fill_step(page, await read(page, company="Haleon"), AnswerBank(bank), no_sleep, company="Haleon")
    assert out == FillOutcome((62, 63), (), None), out
    assert not await page.is_checked("#workExperience-1--currentlyWorkHere")
    to = '[data-automation-id="formField-endDate"] '
    assert [await value(page, to + f'[data-automation-id="dateSection{p}-input"]') for p in ("Month", "Year")] == ["12", "2026"]


async def test_read_step_waits_for_loading_sections_before_reading(page):
    """TVH: My Information renders "Loading" skeletons and sets Country while they show."""
    await load(page, "05_my_information.html", """
      const btn = document.querySelector('#country--country');
      btn.textContent = 'Select One'; btn.value = '';
      const sec = document.querySelector('[aria-labelledby="Legal-Name-section"]');
      const sk = document.createElement('div');
      sk.innerHTML = '<div>Loading</div><div aria-hidden="true"><div></div></div>';
      sec.prepend(sk);
      setTimeout(() => { sk.remove(); btn.textContent = 'India'; btn.value = 'c4f7'; }, 300);
    """)
    step = await read(page)
    assert by_key(step)["country"].value == "India"


# The open list sits over the dropdown above it (it opened upward), so a click on that dropdown hits the list.
COVERING_PROMPT = """window.__STICKY_PROMPT = true;
new MutationObserver(() => document.querySelectorAll('[data-popper-placement]').forEach(p => {
  if (!p.querySelector('[data-automation-id="responsiveMonikerPrompt"]') || p.dataset.placed) return;
  const r = document.querySelector('#education-191--degree').getBoundingClientRect();
  p.dataset.placed = '1';
  Object.assign(p.style, {position: 'fixed', left: (r.left - 20) + 'px', top: (r.top - 20) + 'px',
                          width: (r.width + 40) + 'px', height: (r.height + 40) + 'px', background: '#fff', zIndex: 9999});
})).observe(document.body, {childList: true, subtree: true});"""


async def test_a_prompt_that_ignores_escape_is_closed_after_its_options_are_read(page):
    # Live Verizon 2026-12-14: reading Citizenship's options left its list open over Gender, whose
    # "Male" then could not be chosen. A list that ignores Escape closes on a click outside it.
    await load(page, "07_my_experience.html", COVERING_PROMPT)
    step = await read(page)
    field = next(f for f in step.fields if f.label.startswith("Field of Study"))
    assert await form.PlaywrightStepDriver(page).prompt_options(field, "Biology") == ("Biology",)
    assert await page.locator('[data-automation-id="responsiveMonikerPrompt"]').count() == 0
    bank = AnswerBank([E(1, "Degree", "Bachelors", ["degree"], "choice"),
                       E(2, "Field of study", "Biology", ["field of study"], "choice")])
    out = await fill_step(page, await read(page), bank, no_sleep)
    assert out.unsupported is None and out.unknown == () and set(out.filled) == {1, 2}
    assert await text(page, "#education-191--degree") == "Bachelors"


# --- B1 (dentsu): "How did you hear about us?" option that opens a list of its own ---

GROUPED = "window.__AUTO_PICK_PROMPT = false; window.__PROMPTS.source = ['Job Sites', 'Career Fair'];"


async def test_source_group_opens_and_its_job_site_is_chosen(page):
    await haleon(page, GROUPED + "window.__GROUPS = {'Job Sites': "
                 "['Career Builder', 'Glassdoor', 'LinkedIn corporate page', 'Twitter']};")
    step = await read(page, company="Haleon")
    prev = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    out = await fill_step(page, step, AnswerBank([*NAMES, prev]), no_sleep, company="Haleon")
    assert out.unsupported is None and out.unknown == (), out
    assert await source_pills(page) == ["LinkedIn corporate page"]


async def test_source_group_falls_back_to_other(page):
    await haleon(page, GROUPED + "window.__GROUPS = {'Job Sites': ['Career Builder', 'Twitter', 'Other']};")
    step = await read(page, company="Haleon")
    prev = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    out = await fill_step(page, step, AnswerBank([*NAMES, prev]), no_sleep, company="Haleon")
    assert out.unsupported is None, out
    assert await source_pills(page) == ["Other"]


# Live Salesforce 2026-12-24: 30 sources, of which only the rows in view are in the page.
VIRTUAL_LIST = """new MutationObserver(() => document.querySelectorAll('[data-automation-id="activeListContainer"]').forEach(list => {
  const rows = [...list.children];
  if (list.dataset.virtual || rows.length < 10) return;
  list.dataset.virtual = '1';
  Object.assign(list.style, {height: '160px', overflow: 'auto', position: 'relative'});
  const inner = document.createElement('div');
  Object.assign(inner.style, {height: rows.length * 32 + 'px', position: 'relative'});
  rows.forEach((r, i) => Object.assign(r.style, {position: 'absolute', top: i * 32 + 'px', height: '32px'}));
  const draw = () => inner.replaceChildren(...rows.filter((r, i) => i * 32 > list.scrollTop - 64 && i * 32 < list.scrollTop + 224));
  list.replaceChildren(inner);
  list.addEventListener('scroll', () => setTimeout(draw, 30));
  draw();
})).observe(document.body, {childList: true, subtree: true});"""
SALESFORCE = ["Alumni Network", "Anthropic", "Award Announcement - Employer Recognition", "ClearanceJobs", "Equality Event",
              "Facebook", "First Source", "Gemini", "Glassdoor", "Handshake", "Indeed", "Instagram",
              "Invited by a Salesforce Recruiter", "jobactive Australia"]


@pytest.mark.parametrize("below,chosen", [(["LinkedIn", "Twitter"], "LinkedIn"), (["Twitter", "University"], "Indeed")])
async def test_a_long_source_group_is_read_to_its_end_before_choosing(page, below, chosen):
    await haleon(page, GROUPED + "window.__GROUPS = {'Job Sites': %s};" % json.dumps([*SALESFORCE, *below]) + VIRTUAL_LIST)
    step = await read(page, company="Haleon")
    prev = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    out = await fill_step(page, step, AnswerBank([*NAMES, prev]), no_sleep, company="Haleon")
    assert out.unsupported is None, out
    assert await source_pills(page) == [chosen]


async def test_source_group_with_nothing_usable_stops_the_step(page):
    await haleon(page, GROUPED + "window.__GROUPS = {'Job Sites': ['Career Builder', 'Twitter']};")
    step = await read(page, company="Haleon")
    prev = E(70, "Previously worked for this company", "No", ["previously worked for this company"], "choice")
    out = await fill_step(page, step, AnswerBank([*NAMES, prev]), no_sleep, company="Haleon")
    assert out.unsupported and "lists nothing to choose" in out.unsupported
    assert await source_pills(page) == []


async def test_my_experience_is_corrected_from_the_saved_work_and_education(page):
    """The real page: what Workday read from the resume gives way to what the owner saved."""
    await load(page, "07_my_experience.html")
    await page.evaluate(SPIN_JS, True)
    what = "Built the ranking service. " * 20
    bank = AnswerBank([], History(
        work=(Work("Senior Engineer", "Acme Labs", "Pune", "2021-07", "", True, what),),
        education=(Education("Example Institute", "B.Tech", "Computer Science"),)))
    out = await fill_step(page, await read(page), bank, no_sleep)
    assert out.unsupported is None and out.unknown == ()
    assert await value(page, "#workExperience-185--jobTitle") == "Senior Engineer"
    assert await value(page, "#workExperience-185--companyName") == "Acme Labs"
    assert await value(page, "#workExperience-185--location") == "Pune"
    assert await value(page, "#workExperience-185--roleDescription") == what.strip()
    assert await value(page, "#education-191--schoolName") == "Example Institute"
    assert await text(page, "#education-191--degree") == "Bachelors"
    pills = page.locator('[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItem"]')
    assert await pills.all_inner_texts() == ["Computer Science"]
    # Read again, nothing is left to correct.
    again = await fill_step(page, await read(page), bank, no_sleep)
    assert again.unknown == () and not again.reread


async def test_a_box_ticked_by_the_resume_can_be_unticked(page):
    await load(page, "20_haleon_currently_work_here.html")
    box = page.locator('[data-fkit-id="workExperience-1--currentlyWorkHere"] input[type="checkbox"]')
    f = by_key(await read(page))["currentlyWorkHere"]
    driver = form.PlaywrightStepDriver(page)
    await driver.check(f)
    assert await box.is_checked()
    await driver.uncheck(f)
    assert not await box.is_checked()
    await driver.uncheck(f)
    assert not await box.is_checked()


ERRORS_HTML = """<main><div data-automation-id="errorHeading"><ul>
 <li><button aria-describedby="h1">Error - Job Title</button><div id="h1">This value has invalid characters.</div></li>
 <li><button aria-describedby="h2">Error - Country</button><div id="h2">The field Country is required and must have a value.</div></li>
</ul></div>
<div data-fkit-id="workExperience-2--jobTitle"><input aria-invalid="true"></div>
<div data-fkit-id="workExperience-1--jobTitle"><input aria-invalid="false"></div></main>"""


async def test_the_error_panel_is_read_item_by_item(page):
    await page.set_content(ERRORS_HTML)
    st = await PlaywrightApplyPage(page).state()
    assert st.errors == (("Job Title", "This value has invalid characters."),
                         ("Country", "The field Country is required and must have a value."))
    assert st.invalid_ids == ("workExperience-2--jobTitle",)


# A prompt that takes one value covers its search box while it holds one (live TIAA, PwC, Philips).
COVER_SEARCH_WHEN_FILLED = """
document.head.appendChild(Object.assign(document.createElement('style'), {textContent:
  '[data-automation-id="formField-fieldOfStudy"] [data-automation-id="multiselectInputContainer"] { position: relative }' +
  '[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItemList"]:has([data-automation-id="selectedItem"]) { position: absolute; inset: 0; margin: 0; z-index: 1 }'}));
"""


@pytest.mark.parametrize("saved, shown", [("Chemistry", "Chemistry"), ("Biology and Life", "Biology")])
async def test_a_filled_field_of_study_is_corrected_or_kept(page, saved, shown):
    """The saved value replaces the wrong one; one the list lacks leaves the close value in place."""
    await load(page, "07_my_experience.html", COVER_SEARCH_WHEN_FILLED)
    f = by_key(await read(page))["fieldOfStudy"]
    await form.PlaywrightStepDriver(page).choose_prompt(f, "Biology", "Biology")
    bank = AnswerBank([E(1, "Degree", "Bachelors", ["degree"], "choice")],
                      History(education=(Education("Example Institute", "B.Tech", saved),)))
    step = await read(page)
    assert by_key(step)["fieldOfStudy"].value == "Biology"
    out = await fill_step(page, step, bank, no_sleep)
    assert out.unsupported is None and out.unknown == ()
    pills = page.locator('[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItem"]')
    assert await pills.all_inner_texts() == [shown]


NO_MATCHES = COVER_SEARCH_WHEN_FILLED + """
window.__NO_MATCHES = true; window.__noMatches = 0;
window.__PROMPTS.fieldOfStudy = ['Accounting', 'Biology', 'Communication', 'Computer Science', 'Dance'];
"""


@pytest.mark.parametrize("had, saved, shown", [
    ("Computer Science", "Computer Science and Engineering", ["Computer Science"]),  # live TIAA: close enough, put back
    ("Dance", "Computer Science and Engineering", ["Computer Science"]),  # its first part is on the list
    (None, "Computer Science and Engineering", ["Computer Science"]),  # live PwC: nothing there yet
    (None, "Naval Architecture", []),  # optional and not on the list: left empty
])
async def test_no_matches_found_is_not_taken_for_results(page, had, saved, shown):
    await load(page, "07_my_experience.html", NO_MATCHES)
    if had:
        f = by_key(await read(page))["fieldOfStudy"]
        await form.PlaywrightStepDriver(page).choose_prompt(f, had, had)
    bank = AnswerBank([E(1, "Degree", "Bachelors", ["degree"], "choice")],
                      History(education=(Education("Example Institute", "B.Tech", saved),)))
    out = await fill_step(page, await read(page), bank, no_sleep)
    assert out.unsupported is None and out.unknown == ()
    pills = page.locator('[data-automation-id="formField-fieldOfStudy"] [data-automation-id="selectedItem"]')
    assert await pills.all_inner_texts() == shown
