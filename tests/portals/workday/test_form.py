"""Pure tests for the Workday step engine: the decisions fill_step makes, against a fake driver.

The fake driver records every DOM action. It has no navigation method at all, mirroring the real
driver: fill_step never clicks Next / Save and Continue / Submit (one `pageFooterNextButton`).
"""
import itertools
from dataclasses import replace

import pytest

from jobapp.answers import AnswerBank, Question
from jobapp.models import AnswerEntry
from jobapp.portals.workday.form import (
    AutoChosen, FieldView, FillError, FillOutcome, StepView, fill_step, national_number, parse_date,
    parse_date_answer, question_text, is_consent,
)
from helpers import no_sleep

_ids = itertools.count(100)


def E(label, answer, aliases=(), kind="text", id=None):
    return AnswerEntry(id=id if id is not None else next(_ids), label=label, answer=answer,
                       aliases=list(aliases), kind=kind)


def F(aid, label, kind="text", options=(), required=False, value="", section=""):
    return FieldView(aid, label, kind, tuple(options), required, value, section)


def C(label, section="", title="My Information", company="", intro=""):
    """The question text of a consent item: company — step — step intro — section — label."""
    return " — ".join(p for p in (company, title, intro, section, label) if p)


SOURCES = ("Campus Team Referral", "Company Career Site", "Current Contingent Worker", "Former Employee",
           "I am an employee", "I know someone in the company", "Job Advert/Job Board")
DEVICE_TYPES = ("Business", "Mobile", "Telephone")
DEGREES = ("High School", "Associates", "Bachelors", "Masters", "Doctorate", "MBA")
WORKED_HERE = ("Have you ever worked at Expedia or any of its affiliates in any capacity, e.g., full time or "
               "part time employee, independent contractor, vendor, agency or temporary worker?")
BACKGROUND = ("Should you receive an offer of employment requiring us to complete a criminal background check, "
              "would you be willing to authorise such processing?")
NO_AI = 'I will not use AI during the assessment. Please enter "Yes" if you acknowledge.'

SOURCE = F("source--source", "How Did You Hear About Us?", "choice", SOURCES, True)
FIRST = F("name--legalName--firstName", "Given Name(s)", required=True, value="JANE")
LAST = F("name--legalName--lastName", "Family Name", required=True, value="DOE")


class FakeDriver:
    def __init__(self, prompt_results=None):
        self.calls = []
        self.prompt_results = prompt_results or {}

    async def type_text(self, field, value):
        self.calls.append(("type", field.automation_id, value))

    async def clear_text(self, field):
        self.calls.append(("clear", field.automation_id))

    async def choose_option(self, field, label):
        self.calls.append(("choose", field.automation_id, label))

    async def prompt_options(self, field, search):
        self.calls.append(("search", field.automation_id, search))
        return tuple(self.prompt_results.get(field.automation_id, ()))

    async def choose_prompt(self, field, search, label):
        self.calls.append(("pick", field.automation_id, label))

    async def remove_pill(self, field, label):
        self.calls.append(("unpick", field.automation_id, label))

    async def check(self, field):
        self.calls.append(("check", field.automation_id))

    async def set_date(self, field, day, month, year):
        self.calls.append(("date", field.automation_id, day, month, year))

    async def attach_file(self, field, path):
        self.calls.append(("attach", field.automation_id, path))

    def fills(self):
        return [c for c in self.calls if c[0] != "search"]


async def run(fields, entries, driver=None, title="My Information", company="", intro=""):
    driver = driver or FakeDriver()
    step = StepView(title, tuple(fields), False, intro=intro)
    out = await fill_step(driver, step, AnswerBank(entries), no_sleep, company=company)
    assert isinstance(out, FillOutcome)
    return out, driver


# --- the brief's tests ---

async def test_unknown_required_field_stops_before_next():
    fields = [
        SOURCE,
        F("primaryQuestionnaire--q1", WORKED_HERE, "choice", ("Yes", "No"), True),
        F("primaryQuestionnaire--q2", BACKGROUND, "choice", ("Yes", "No"), True),
        F("education-1--schoolName", "School or University", required=True),
        F("primaryQuestionnaire--q3", "Notice period if currently employed", "text"),  # optional
    ]
    # The bank answers the first question only: nothing may be filled, every unknown is listed.
    out, driver = await run(fields, [E("How did you hear about us", "Company Career Site",
                                       ["how did you hear about us"], "choice")])
    assert driver.calls == []  # nothing typed or picked, and the driver cannot navigate at all
    assert not any(hasattr(driver, n) for n in ("click_next", "next", "submit", "save_and_continue"))
    assert out.filled == () and out.unsupported is None
    assert out.unknown == (
        Question(WORKED_HERE, "choice", ("Yes", "No")),
        Question(C(BACKGROUND), "choice", ("Yes", "No")),  # consent: asked with its context
        Question("Education \u2014 School or University", "text", ()),  # round 7: section-qualified
    )


async def test_prefilled_fields_not_overwritten():
    fields = [
        F("workExperience-1--jobTitle", "Job Title", required=True, value="Data Scientist"),
        F("country--country", "Country", "choice", ("India", "Spain"), True, "India"),
        F("workExperience-1--currentlyWorkHere", "Work Experience: I currently work here", "checkbox", value="true"),
        F("primaryQuestionnaire--q1", WORKED_HERE, "choice", ("Yes", "No"), True, "No"),
        F("workExperience-1--startDate", "From", "date", required=True, value="6/2020"),
    ]
    entries = [E("Job Title", "Analyst", ["job title"]), E("Country", "Spain", ["country"], "choice"),
               E(WORKED_HERE, "Yes", [], "choice"), E("From", "01/01/2019", ["from"])]
    out, driver = await run(fields, entries)
    assert driver.calls == [] and out == FillOutcome((), (), None)


async def test_choice_maps_to_existing_option_or_unknown():
    # (Round 3: "How did you hear about us" now follows owner decision B, so a Degree stands in.)
    degree = F("education-1--degree", "Degree", "choice", DEGREES, True)
    entry = E("Degree", "Bachelors", ["degree"], "choice", id=7)
    out, driver = await run([degree], [entry])
    assert driver.calls == [("choose", degree.automation_id, "Bachelors")]
    assert out == FillOutcome((7,), (), None)

    entry.answer = "B.Tech in Mechanics"  # matches no option: ask the owner, with the real options
    out, driver = await run([degree], [entry])
    assert driver.calls == []
    assert out.unknown == (Question("Degree", "choice", DEGREES),)


async def test_optional_fields_left_alone():
    fields = [
        F("name--legalName--firstNameLocal", "Local Given Name(s)"),
        F("phoneNumber--extension", "Phone Extension"),
        F("primaryQuestionnaire--q3", "Notice period if currently employed"),
        F("personalInfoPerson--gender", "Gender", "choice", ("Female", "Male", "Undeclared")),
        F("workExperience-1--roleDescription", "Role Description"),
        F("skills--skills", "Type to Add Skills", "multi"),
        F("primaryQuestionnaire--q4", "Would you be open to relocation?", "choice",
          ("Nationally", "Internationally", "No")),
        F("education-1--gradeAverage", "Overall Result (GPA)"),
        F("socialNetworkAccounts--linkedInAccount", "If you would like us to view your LinkedIn profile, "
          "provide your profile URL (i.e. https://www.linkedin.com/in/YOURNAME)."),
    ]
    entries = [E("Local Given Name(s)", "J", ["local given name s"]), E("Phone Extension", "12", ["phone extension"]),
               E("Notice period", "30 days", ["notice period"]), E("Gender", "Female", ["gender"], "choice"),
               E("Skills", "Python", ["skills", "type to add skills"]),
               E("Would you be open to relocation?", "Nationally", [], "choice"),
               E("Overall Result (GPA)", "8.5", ["overall result gpa"])]
    # No LinkedIn URL in the bank: the whitelisted optional field is left alone too, never asked.
    out, driver = await run(fields, entries)
    assert driver.calls == [] and out == FillOutcome((), (), None)


# --- R15 (a) names ---

async def test_names_always_set_from_bank_in_saved_case():
    entries = [E("First name", "Jane", ["first name", "given name", "given names", "given name s"], id=1),
               E("Last name", "Doe", ["last name", "family name", "surname"], id=2)]
    out, driver = await run([FIRST, LAST], entries)
    assert driver.calls == [("type", FIRST.automation_id, "Jane"), ("type", LAST.automation_id, "Doe")]
    assert out.filled == (1, 2)

    same = [F(FIRST.automation_id, FIRST.label, required=True, value="Jane"),
            F(LAST.automation_id, LAST.label, required=True, value="Doe")]
    out, driver = await run(same, entries)
    assert driver.calls == [] and out.filled == ()


async def test_names_kept_when_bank_blank_and_asked_when_both_blank():
    entries = [E("First name", "", ["first name", "given name s"]), E("Last name", "", ["last name", "family name"])]
    out, driver = await run([FIRST, LAST], entries)
    assert driver.calls == [] and out == FillOutcome((), (), None)
    empty = F(FIRST.automation_id, FIRST.label, required=True, value="")
    out, _ = await run([empty], entries)
    assert out.unknown == (Question("First name", "text", ()),)


# --- R15 (b) address ---

ADDR1 = F("address--addressLine1", "Address Line 1", value="SENIOR DATA SCIENTIST | PYTHON")
CITY = F("address--city", "City", value="Bengaluru")
POSTAL = F("address--postalCode", "Postal Code")
ADDR2 = F("address--addressLine2", "Address Line 2", value="PYTHON | SQL | SPARK")


async def test_address_set_from_bank_when_saved():
    entries = [E("Address line 1", "12 MG Road", ["address line 1", "address"], id=1),
               E("City", "Pune", ["city"], id=2), E("Postal code", "411001", ["postal code"], id=3)]
    out, driver = await run([ADDR1, CITY, POSTAL], entries)
    assert driver.calls == [("type", ADDR1.automation_id, "12 MG Road"), ("type", CITY.automation_id, "Pune"),
                            ("type", POSTAL.automation_id, "411001")]
    assert out.filled == (1, 2, 3)


async def test_optional_address_lines_cleared_when_bank_blank_never_invented():
    # R18: only the address lines (where autofill put the resume heading) are cleared; City / State /
    # Postal code / Country that autofill filled are kept.
    state = F("address--countryRegion", "State", "choice", ("Karnataka", "Maharashtra"), value="Karnataka")
    filled_postal = F("address--postalCode", "Postal Code", value="560001")
    entries = [E("Address line 1", "", ["address line 1", "address"]), E("City", "", ["city"]),
               E("Postal code", "", ["postal code"]), E("State", "", ["state"], "choice")]
    out, driver = await run([ADDR1, ADDR2, CITY, filled_postal, state], entries)
    assert driver.calls == [("clear", ADDR1.automation_id), ("clear", ADDR2.automation_id)]
    assert out == FillOutcome((), (), None)


async def test_required_address_never_cleared():
    req = F("address--addressLine1", "Address Line 1", required=True, value="Something")
    out, driver = await run([req], [E("Address line 1", "", ["address line 1"])])
    assert driver.calls == [] and out == FillOutcome((), (), None)
    req_empty = F("address--addressLine1", "Address Line 1", required=True)
    out, driver = await run([req_empty], [E("Address line 1", "", ["address line 1"])])
    assert driver.calls == [] and out.unknown == (Question("Address line 1", "text", ()),)


async def test_state_dropdown_from_bank():
    state = F("address--countryRegion", "State", "choice", ("Karnataka", "Maharashtra"))
    out, driver = await run([state], [E("State", "Maharashtra", ["state", "state province"], "choice", id=5)])
    assert driver.calls == [("choose", state.automation_id, "Maharashtra")] and out.filled == (5,)


# --- R15 (c) phone ---

@pytest.mark.parametrize("raw,want", [
    ("+91-98765 43210", "9876543210"),
    ("+91 (98765) 43210", "9876543210"),
    ("0091 98765-43210", "9876543210"),
    ("098765 43210", "9876543210"),
    ("98765.43210", "9876543210"),
    ("9876543210", "9876543210"),
    ("919876543210", "9876543210"),  # the bank's code, then exactly 10 national digits
    ("91987654321", "91987654321"),  # code-like start but the rest is not 10 digits: kept
    ("", ""),
])
def test_national_number_strips_country_code_trunk_zero_and_punctuation(raw, want):
    assert national_number(raw, ("91",)) == want


def test_national_number_refuses_what_it_cannot_strip():
    assert national_number("+44 20 7946 0000", ("91",)) is None  # another country's code
    assert national_number("+91 98765 43210", ()) is None  # no code known to strip
    assert national_number("<phoneNumber>", ("91",)) is None  # not a phone number


def test_national_number_trunk_zero_only_for_india_and_code_only_with_plus_or_length():
    assert national_number("098765 43210", ()) == "09876543210"  # country unknown: 0 kept
    assert national_number("07946 000000", ("44",)) == "07946000000"  # not India: 0 kept
    assert national_number("+44 7946 000000", ("44",)) == "7946000000"  # "+": a known code is stripped
    assert national_number("447946000000", ("44",)) == "447946000000"  # no national length known for 44


COUNTRY_CODE = F("phoneNumber--countryPhoneCode", "Country Phone Code", "choice", (), True, "India (+91)")
PHONE = F("phoneNumber--phoneNumber", "Phone Number", required=True, value="+91-98765 43210")
DEVICE = F("phoneNumber--phoneType", "Phone Device Type", "choice", DEVICE_TYPES, True, "Mobile")


async def test_phone_typed_as_national_digits_from_bank():
    entries = [E("Phone number", "+91 98765 43211", ["phone number", "mobile number"], id=3)]
    out, driver = await run([COUNTRY_CODE, PHONE], entries)
    assert driver.calls == [("type", PHONE.automation_id, "9876543211")] and out.filled == (3,)


async def test_autofilled_phone_reduced_to_national_digits_when_bank_blank():
    out, driver = await run([COUNTRY_CODE, PHONE], [E("Phone number", "", ["phone number"])])
    assert driver.calls == [("type", PHONE.automation_id, "9876543210")] and out == FillOutcome((), (), None)
    ok = F(PHONE.automation_id, PHONE.label, required=True, value="9876543210")
    out, driver = await run([COUNTRY_CODE, ok], [])
    assert driver.calls == []


async def test_phone_with_unknown_country_code_is_unsupported():
    out, driver = await run([COUNTRY_CODE, F(PHONE.automation_id, PHONE.label, required=True)],
                            [E("Phone number", "+44 20 7946 0000", ["phone number"])])
    assert driver.calls == [] and out.unsupported and "Phone Number" in out.unsupported


async def test_country_phone_code_and_device_type_from_bank():
    code = F("phoneNumber--countryPhoneCode", "Country Phone Code", "choice", (), True, "")
    device = F("phoneNumber--phoneType", "Phone Device Type", "choice", DEVICE_TYPES, True, "Telephone")
    entries = [E("Country phone code", "India (+91)", ["country phone code"], id=1),
               E("Phone device type", "Mobile", ["phone device type"], "choice", id=2)]
    driver = FakeDriver({code.automation_id: ("India (+91)", "Indonesia (+62)")})
    out, driver = await run([device, code], entries, driver)
    assert driver.calls == [("search", code.automation_id, "India (+91)"),
                            ("choose", device.automation_id, "Mobile"),
                            ("pick", code.automation_id, "India (+91)")]
    assert out.filled == (2, 1)


async def test_prefilled_country_phone_code_kept_when_it_agrees_with_bank():
    entries = [E("Country phone code", "+91", ["country phone code"])]
    out, driver = await run([COUNTRY_CODE], entries)
    assert driver.calls == [] and out == FillOutcome((), (), None)
    entries = [E("Country phone code", "+44", ["country phone code"])]
    out, driver = await run([COUNTRY_CODE], entries)
    assert driver.calls == [] and out.unsupported and "Country Phone Code" in out.unsupported


# --- R15 (d) optional whitelist ---

async def test_whitelisted_optional_fields_filled_from_bank_only():
    linkedin = F("socialNetworkAccounts--linkedInAccount", "If you would like us to view your LinkedIn profile, "
                 "provide your profile URL (i.e. https://www.linkedin.com/in/YOURNAME).")
    study = F("education-1--fieldOfStudy", "Field of Study", "choice")
    degree = F("education-1--degree", "Degree", "choice", DEGREES)
    source = F("source--source", "How Did You Hear About Us?", "choice", SOURCES)
    skills = F("skills--skills", "Type to Add Skills", "multi")
    entries = [E("LinkedIn URL", "https://www.linkedin.com/in/jane", ["linkedin"], id=1),
               E("Field of study", "Computer Science", ["field of study"], "choice", id=2),
               E("Degree", "Bachelors", ["degree"], "choice", id=3),
               E("How did you hear about us", "Job Advert/Job Board", ["how did you hear about us"], "choice", id=4),
               E("Skills", "Python", ["skills", "type to add skills"])]
    driver = FakeDriver({study.automation_id: ("Computer Engineering", "Computer Science")})
    out, driver = await run([linkedin, study, degree, source, skills], entries, driver)
    assert driver.calls == [
        ("search", study.automation_id, "Computer Science"),
        ("type", linkedin.automation_id, "https://www.linkedin.com/in/jane"),
        ("pick", study.automation_id, "Computer Science"),
        ("choose", degree.automation_id, "Bachelors"),
        ("choose", source.automation_id, "Company Career Site"),  # owner decision B beats the bank (round 3)
    ]
    assert out == FillOutcome((1, 2, 3), (), None)


async def test_prompt_with_no_matching_search_result_is_asked_with_the_results():
    study = F("education-1--fieldOfStudy", "Field of Study", "choice", required=True)
    driver = FakeDriver({study.automation_id: ("Computer Engineering", "Computer Graphics")})
    out, driver = await run([study], [E("Field of study", "Biology", ["field of study"], "choice")], driver)
    assert driver.fills() == []
    assert out.unknown == (Question("Field of study", "choice", ("Computer Engineering", "Computer Graphics")),)


async def test_required_empty_prompt_without_answer_is_asked_as_text():
    study = F("education-1--fieldOfStudy", "Field of Study", "choice", required=True)
    out, driver = await run([study], [])
    assert driver.calls == [] and out.unknown == (Question("Field of study", "text", ()),)


# --- R15 (e) honeypot, hidden, file ---

async def test_honeypot_never_touched_and_file_never_filled_from_the_bank():
    # Round 9 changed R15 (e) for files: an empty required Resume/CV field gets the resume (never a bank answer).
    fields = [F("beecatcher", "Enter website. This input is for robots only", required=True),
              F("resumeAttachments--attachments", "Upload a file (5MB max)", "file", required=True)]
    out, driver = await run(fields[:1], [E("Enter website", "x", ["enter website"])])
    assert driver.calls == [] and out == FillOutcome((), (), None)
    out, driver = await run_files(fields, [E("Enter website", "x", ["enter website"]),
                                           E("Upload a file", "x", ["upload a file"])])
    assert driver.calls == [("attach", "resumeAttachments--attachments", "/r/Resume.pdf")]
    assert out == FillOutcome((), (), None)


# --- consent / acknowledgement / disclosure ---

AGREE = F("termsAndConditions--acceptTermsAndAgreements", "I agree", "checkbox", required=True,
          section="Terms and Conditions")
AGREE_Q = C("I agree", "Terms and Conditions")


async def test_consent_checkbox_only_from_exact_saved_answer():
    near = E("I agree to the terms and conditions", "Yes", ["i agree to the terms and conditions"], "choice")
    out, driver = await run([AGREE], [near])
    assert driver.calls == [] and out.unknown == (Question(AGREE_Q, "choice", ("Yes", "No")),)

    exact = E(AGREE_Q, "Yes", [], "choice", id=9)
    out, driver = await run([AGREE], [exact])
    assert driver.calls == [("check", AGREE.automation_id)] and out.filled == (9,)

    exact.answer = "No"
    out, driver = await run([AGREE], [exact])
    assert driver.calls == [] and out.unsupported and "I agree" in out.unsupported


async def test_required_acknowledgement_never_defaulted():
    ack = F("primaryQuestionnaire--q9", NO_AI, "choice", ("Yes", "No"), True)
    bg = F("primaryQuestionnaire--q7", BACKGROUND, "choice", ("Yes", "No"), True)
    # Generic yes-ish entries in the bank must not answer consent questions.
    entries = [E("Acknowledge", "Yes", ["acknowledge", "i acknowledge"], "choice"),
               E("Background check", "Yes", ["background check"], "choice"),
               E(NO_AI, "Yes", [], "choice"), E(BACKGROUND, "Yes", [], "choice")]  # bare wording, no context
    out, driver = await run([ack, bg], entries, title="Application Questions", company="Expedia")
    assert driver.calls == []
    ack_q, bg_q = (C(t, title="Application Questions", company="Expedia") for t in (NO_AI, BACKGROUND))
    assert out.unknown == (Question(ack_q, "choice", ("Yes", "No")), Question(bg_q, "choice", ("Yes", "No")))
    saved = [E(ack_q, "Yes", [], "choice", id=1), E(bg_q, "Yes", [], "choice", id=2)]
    out, driver = await run([ack, bg], saved, title="Application Questions", company="Expedia")
    assert driver.calls == [("choose", ack.automation_id, "Yes"), ("choose", bg.automation_id, "Yes")]


# --- dates, multi, kinds ---

@pytest.mark.parametrize("raw,want", [("15/06/2020", (15, 6, 2020)), ("2020-06-15", (15, 6, 2020)),
                                      ("June 2020", None), ("31/02/2020", None), ("", None)])
def test_parse_date(raw, want):
    assert parse_date(raw) == want


async def test_date_filled_only_from_parseable_bank_value():
    start = F("workExperience-1--startDate", "From", "date", ("date",), required=True)
    wx = "Work Experience \u2014 From"
    out, driver = await run([start], [E(wx, "2020-06-15", [], id=4)])
    assert driver.calls == [("date", start.automation_id, 15, 6, 2020)] and out.filled == (4,)
    # round 7: a full-date widget with a month-only answer is asked as a date, never unsupported
    out, driver = await run([start, AGREE], [E(wx, "June 2020", []), E(AGREE_Q, "Yes", [], "choice")])
    assert driver.calls == [] and out.unsupported is None
    assert out.unknown == (Question(wx, "date", ("date",)),)


SKILLS = F("skills--skills", "Type to Add Skills", "multi", required=True)


class SkillDriver(FakeDriver):
    LIST = ("Python", "Python (Programming Language)", "SQL", "C++", "C")

    async def prompt_options(self, field, search):
        self.calls.append(("search", field.automation_id, search))
        return tuple(x for x in self.LIST if search.lower() in x.lower())


async def test_required_skills_take_the_owners_skills_that_the_list_has():
    out, driver = await run([SKILLS], [E("Skills (separate with commas)", "python, SQL, Prompt Engineering, C", [], id=9)],
                            driver=SkillDriver())
    assert driver.fills() == [("pick", "skills--skills", x) for x in ("Python", "SQL", "C")]
    assert out.filled == (9,) and out.unknown == () and out.unsupported is None


async def test_required_skills_are_asked_when_unknown_or_none_is_on_the_list():
    ask = (Question("Skills (separate with commas)", "text"),)
    out, driver = await run([SKILLS], [], driver=SkillDriver())
    assert out.unknown == ask and driver.calls == []
    out, driver = await run([SKILLS], [E("Skills", "Kung fu", [])], driver=SkillDriver())
    assert out.unknown == ask and driver.fills() == []


async def test_skills_the_resume_already_added_or_optional_skills_are_left_alone():
    for f in (F("skills--skills", "Type to Add Skills", "multi", required=True, value="Python"),
              F("skills--skills", "Type to Add Skills", "multi")):
        out, driver = await run([f], [E("Skills", "SQL", [])], driver=SkillDriver())
        assert driver.calls == [] and out.unknown == ()


async def test_another_required_multi_select_is_still_unsupported():
    out, driver = await run([F("x--tools", "Tools", "multi", required=True)], [E("Tools", "Python", [])])
    assert driver.calls == [] and out.unsupported


async def test_number_and_text_typed_only_into_their_kinds():
    years = F("primaryQuestionnaire--q5", "Years of experience in Python", "number", required=True)
    out, driver = await run([years], [E("Years of experience in Python", "five", [], "number")])
    assert driver.calls == [] and out.unknown == (Question("Years of experience in Python", "number", ()),)
    out, driver = await run([years], [E("Years of experience in Python", "5", [], "number", id=3)])
    assert driver.calls == [("type", years.automation_id, "5")] and out.filled == (3,)


async def test_review_step_fills_nothing():
    out = await fill_step(FakeDriver(), StepView("Review", (), True), AnswerBank([]), no_sleep)
    assert out == FillOutcome((), (), None)


async def test_delay_before_each_action():
    seen = []

    async def delay():
        seen.append(1)
    entries = [E("First name", "Jane", ["first name", "given name s"]), E("Last name", "Doe", ["last name", "family name"])]
    await fill_step(FakeDriver(), StepView("My Information", (FIRST, LAST), False), AnswerBank(entries), delay)
    assert len(seen) == 2


# --- R17 + fix round: consent is answered only for the same company, step text and wording ---

TERMS_INTRO = ("By checking this box, I consent to my disclosed data being stored and used as described above for "
               "this application.")
BOX = F("termsAndConditions--acceptTermsAndAgreements", "I agree", "checkbox", required=True,
        section="Terms and Conditions")


async def test_consent_saved_for_one_company_or_intro_does_not_answer_another():
    acme_q = C("I agree", "Terms and Conditions", "Voluntary Disclosures", "Acme", TERMS_INTRO)
    acme = E(acme_q, "Yes", [], "choice", id=11)
    kw = dict(title="Voluntary Disclosures", intro=TERMS_INTRO)
    # the same sentence for another company: asked, with that company's name in the question
    out, driver = await run([BOX], [acme], company="Globex", **kw)
    globex_q = C("I agree", "Terms and Conditions", "Voluntary Disclosures", "Globex", TERMS_INTRO)
    assert driver.calls == [] and out.unknown == (Question(globex_q, "choice", ("Yes", "No")),)
    # the same company with a different intro paragraph (what is being agreed to changed): asked
    other_intro = TERMS_INTRO.replace("this application", "this and future applications")
    out, driver = await run([BOX], [acme], company="Acme", title="Voluntary Disclosures", intro=other_intro)
    assert driver.calls == [] and len(out.unknown) == 1 and other_intro in out.unknown[0].text
    # nearly the same wording (one filler word more): the regular matcher would take it, the exact path not
    near_intro = TERMS_INTRO.replace("I consent", "I kindly consent")
    near_q = C("I agree", "Terms and Conditions", "Voluntary Disclosures", "Acme", near_intro)
    assert AnswerBank([acme]).resolve(Question(near_q, "choice", ("Yes", "No"))) is not None
    out, driver = await run([BOX], [acme], company="Acme", title="Voluntary Disclosures", intro=near_intro)
    assert driver.calls == [] and out.unknown == (Question(near_q, "choice", ("Yes", "No")),)
    # same company, same text: answered
    out, driver = await run([BOX], [acme], company="Acme", **kw)
    assert driver.calls == [("check", BOX.automation_id)] and out.filled == (11,)


async def test_consent_question_text_is_bounded_keeping_start_and_label():
    intro = "Long policy text. " * 200
    out, _ = await run([BOX], [], company="Acme", title="Voluntary Disclosures", intro=intro)
    text = out.unknown[0].text
    assert len(text) <= 1500
    assert text.startswith("Acme — Voluntary Disclosures — Long policy text.") and text.endswith(" — I agree")


async def test_r17_consent_question_ignores_alias_subset_and_fuzzy_matches():
    text = "Do you accept the privacy notice?"
    full = C(text)
    field = F("primaryQuestionnaire--q1", text, "choice", ("Yes", "No"), True)
    # an alias inside the question covering every content word (a regular alias match)
    subset = E("Privacy notice", "Yes", ["information do you accept the privacy notice"], "choice")
    fuzzy = E("My Information — Do you accept the privacy notices", "Yes", [], "choice")
    for entry in (subset, fuzzy):
        assert AnswerBank([entry]).resolve(Question(full, "choice", ("Yes", "No"))) is not None  # regular match
        out, driver = await run([field], [entry])
        assert driver.calls == [] and out.unknown == (Question(full, "choice", ("Yes", "No")),)
    out, driver = await run([field], [E(full, "Yes", [], "choice", id=4)])
    assert driver.calls == [("choose", field.automation_id, "Yes")] and out.filled == (4,)


async def test_r17_normal_question_still_uses_regular_matcher():
    notice = F("primaryQuestionnaire--q2", "What is your notice period?", "text", required=True)
    worked = F("primaryQuestionnaire--q3", WORKED_HERE + " ", "choice", ("Yes", "No"), True)
    entries = [E("Notice period", "30 days", ["notice period", "how soon can you join"], id=1),
               E(WORKED_HERE.rstrip("?"), "No", [], "choice", id=2)]  # fuzzy, not exact
    out, driver = await run([notice, worked], entries, company="Expedia")
    assert driver.calls == [("type", notice.automation_id, "30 days"), ("choose", worked.automation_id, "No")]
    assert out.filled == (1, 2)


@pytest.mark.parametrize("text,consent", [
    ("Are you authorised to work in India?", False),
    ("Are you legally authorized to work in the country?", False),
    ("Are you open to a long-term contract?", False),
    ("Do you accept a hybrid working model?", False),
    (BACKGROUND, True),
    ("I accept the terms of the candidate privacy policy", True),
    ("I certify that the information provided is true", True),
    ("I hereby declare that the above is correct", True),
    ("Declaration of conflicts of interest", True),
    ("I attest that I have read the notice", True),
    ("Please confirm you have read the statement", True),
    ("I understand that false statements may lead to rejection", True),
    ("Voluntary self-identification disclosure", True),
    ("Signature", True),
    ("Please enter Yes if you acknowledge", True),
    ("Gender", True),
])
def test_consent_keywords(text, consent):
    from jobapp.portals.workday.form import is_consent
    assert is_consent(F("primaryQuestionnaire--q", text, "choice", ("Yes", "No"), True)) is consent


async def test_authorised_to_work_uses_the_seeded_alias():
    q = F("primaryQuestionnaire--q4", "Are you authorised to work in India?", "choice", ("Yes", "No"), True)
    entries = [E("Authorised to work in India", "Yes", ["authorised to work in india"], "yes_no", id=6)]
    out, driver = await run([q], entries, company="Expedia")
    assert driver.calls == [("choose", q.automation_id, "Yes")] and out.filled == (6,)


# --- fix round: unreadable required fields, repeating sections ---

async def test_required_field_of_unsupported_type_stops_the_step():
    radio = F("primaryQuestionnaire--q5", "Preferred shift", "unsupported", required=True)
    out, driver = await run([radio, FIRST], [E("First name", "Jane", ["first name", "given name s"])])
    assert driver.calls == [] and out.unsupported == "'Preferred shift' is a required field of an unsupported type"
    optional = F("primaryQuestionnaire--q6", "Anything else", "unsupported")
    out, driver = await run([optional], [])
    assert out == FillOutcome((), (), None)


async def test_several_repeating_entries_needing_the_same_answer_are_left_to_the_owner():
    d1 = F("education-191--degree", "Degree", "choice", DEGREES, True)
    d2 = F("education-192--degree", "Degree", "choice", DEGREES, True)
    bank = [E("Degree", "Bachelors", ["degree"], "choice", id=3)]
    out, driver = await run([d1, d2], bank, title="My Experience")
    assert driver.calls == [] and out.unsupported == "Several Education entries need answers — fill them by hand"
    filled = F("education-192--degree", "Degree", "choice", DEGREES, True, "Masters")
    out, driver = await run([d1, filled], bank, title="My Experience")
    assert driver.calls == [("choose", d1.automation_id, "Bachelors")]
    j1 = F("workExperience-1--jobTitle", "Job Title", required=True)
    j2 = F("workExperience-2--jobTitle", "Job Title", required=True)
    out, _ = await run([j1, j2], [E("Work Experience \u2014 Job title", "Analyst", [])], title="My Experience")
    assert out.unsupported == "Several Work Experience entries need answers — fill them by hand"


# --- Round 3 (Haleon): owner decisions A/B, name labels ---

PREV = E("Previously worked for this company", "No", ["previously worked for this company"], "choice", id=70)


@pytest.mark.parametrize("label,company,tenant", [
    ("Have you worked for Haleon in the past?", "Haleon", "gsknch"),
    ("Have you ever worked at HALEON before?", "Haleon", ""),
    (WORKED_HERE, "Expedia Group", "expedia"),  # tenant name used
    ("Have you ever worked at Expedia or any of its affiliates?", "Expedia Group", ""),  # suffix dropped
    ("Did you previously work for Haleon?", "Haleon", ""),
    # Owner decision A is broad (owner, 2026-12-06): the reviewer's cases are answered "No" too.
    ("Have you ever worked at Expedia or any of its affiliates in any capacity, e.g., full time or part time "
     "employee, independent contractor, vendor, agency or temporary worker?", "Expedia Group", ""),
    ("Have you worked for Haleon under a non-compete agreement?", "Haleon", ""),
    ("Have you worked for Haleon and signed a non-compete?", "Haleon", ""),
    ("Have you ever worked for Haleon's competitor?", "Haleon", ""),
    ("Have you ever worked for Haleon’s competitor?", "Haleon", ""),
    ("Have you worked for Haleon as a contractor?", "Haleon", ""),
    ("Have you worked for Haleon as an intern?", "Haleon", ""),
    ("Have you worked for Haleon Inc?", "Haleon", ""),
    ("Have you worked for Haleon plc before?", "Haleon plc", ""),
    ("Have you worked for Haleon before?", "Haleon plc", ""),
])
async def test_previously_worked_answered_no(label, company, tenant):
    f = F("q--worked", label, "choice", ("Yes", "No"), True)
    step = StepView("My Information", (f,), False)
    driver = FakeDriver()
    out = await fill_step(driver, step, AnswerBank([PREV]), no_sleep, company=company, tenant=tenant)
    assert driver.calls == [("choose", "q--worked", "No")] and out.filled == (70,) and out.unknown == ()


@pytest.mark.parametrize("label", [
    "Are you currently working for Haleon?",
    "Have you worked with Python before?",
    "Do you have relatives working at Haleon?",
    "Have you worked for Haleon? If yes, when?",
    "Have you worked for another consumer health company?",
])
async def test_previously_worked_rule_not_applied_elsewhere(label):
    f = F("q--other", label, "choice", ("Yes", "No"), True)
    out, driver = await run([f], [PREV], company="Haleon")
    assert driver.calls == [] and out.unknown == (Question(label, "choice", ("Yes", "No")),)


EXPEDIA_SOURCES = ("Campus Team Referral", "Company Career Site", "Current Contingent Worker", "Former Employee",
                   "I am an employee", "I know someone in the company", "Job Advert/Job Board")


@pytest.mark.parametrize("options,expected", [
    (EXPEDIA_SOURCES, "Company Career Site"),
    (("Referral", "Job Advert/Job Board", "Careers Page"), "Careers Page"),  # group order, not list order
    (("Referral", "Company Website"), "Company Website"),
    (("Referral", "Newspaper Advertisement", "Job Board"), "Newspaper Advertisement"),
    (("Referral", "Naukri"), "Naukri"),
    (("Referral", "LinkedIn Jobs"), "LinkedIn Jobs"),
])
async def test_how_did_you_hear_picks_by_owner_order(options, expected):
    f = F("source--source", "How Did You Hear About Us?", "choice", options, True)
    out, driver = await run([f], [])  # no bank answer needed
    assert driver.calls == [("choose", "source--source", expected)] and out.unknown == ()


async def test_how_did_you_hear_without_a_match_is_asked_or_bank():
    f = F("source--source", "How Did You Hear About Us?", "choice", ("Referral", "Former Employee"), True)
    out, driver = await run([f], [])
    assert driver.calls == [] and out.unknown == (Question("How did you hear about us", "choice",
                                                          ("Referral", "Former Employee")),)
    out, driver = await run([f], [E("How did you hear about us", "Referral", ["how did you hear about us"],
                                    "choice", id=9)])
    assert driver.calls == [("choose", "source--source", "Referral")] and out.filled == (9,)


class TreeDriver(FakeDriver):
    """A hierarchical "How did you hear" prompt: a search lists the matching leaves of every category."""

    TREE = {"Social Media": ("Facebook", "Instagram"), "Online": ("Job Board - Naukri", "Company Website"),
            "Events": ("Career Fair",), "Agency": ()}

    async def prompt_options(self, field, search):
        self.calls.append(("search", field.automation_id, search))
        leaves = [leaf for kids in self.TREE.values() for leaf in kids] + [k for k, v in self.TREE.items() if not v]
        return tuple(x for x in leaves if search.lower() in x.lower())


async def test_how_did_you_hear_prompt_searches_hierarchical_list_in_order():
    f = F("source--source", "How Did You Hear About Us?", "choice", (), True)  # prompt widget: no options
    driver = TreeDriver()
    out, _ = await run([f], [], driver=driver)
    picks = [c for c in driver.calls if c[0] == "pick"]
    assert picks == [("pick", "source--source", "Company Website")] and out.unknown == ()
    searches = [c[2] for c in driver.calls if c[0] == "search"]
    assert searches.index("Company Website") < len(searches)  # found within the first group's searches
    assert not any(s in ("Advert", "Job Board", "Naukri") for s in searches)  # never reached later groups


async def test_how_did_you_hear_prompt_falls_back_to_job_board_group():
    class NoCareer(TreeDriver):
        TREE = {"Online": ("Job Board - Naukri",), "Other": ("Friend",)}
    driver = NoCareer()
    out, _ = await run([F("source--source", "How Did You Hear About Us?", "choice", (), True)], [], driver=driver)
    assert [c for c in driver.calls if c[0] == "pick"] == [("pick", "source--source", "Job Board - Naukri")]


@pytest.mark.parametrize("aid,label,bank_label", [
    ("legalName--firstName", "Given Name(s)", "First name"),
    ("name--givenName", "Given Name(s)", "First name"),  # unknown key, recognised by label (Haleon)
    ("name--familyName", "Family Name", "Last name"),
    ("nameSection--first", "First Name", "First name"),
])
async def test_name_override_by_key_or_label(aid, label, bank_label):
    f = F(aid, label, required=True, value="JANE" if "First" in bank_label else "DOE")
    entries = [E("First name", "Jane", ["first name"], id=1), E("Last name", "Doe", ["last name"], id=2)]
    out, driver = await run([f], entries)
    assert driver.calls == [("type", aid, "Jane" if bank_label == "First name" else "Doe")]


async def test_local_name_labels_are_not_names():
    f = F("name--localGivenName", "Local Given Name(s)", value="")
    out, driver = await run([f], [E("First name", "Jane", ["first name"], id=1)])
    assert driver.calls == []


async def test_how_did_you_hear_prompt_without_a_group_match_uses_the_bank_then_asks():
    class Plain(TreeDriver):
        TREE = {"Other": ("Friend", "Referral")}
    f = F("source--source", "How Did You Hear About Us?", "choice", (), True)
    entry = E("How did you hear about us", "Referral", ["how did you hear about us"], "choice", id=9)
    driver = Plain()
    out, _ = await run([f], [entry], driver=driver)
    assert [c for c in driver.calls if c[0] == "pick"] == [("pick", "source--source", "Referral")]
    assert out.filled == (9,)
    driver = Plain()
    out, _ = await run([f], [], driver=driver)
    assert [c for c in driver.calls if c[0] == "pick"] == [] and [q.text for q in out.unknown] == \
        ["How did you hear about us"]


# --- Round 5 (live Haleon): a prompt that picks its single search hit on Enter ---

class AutoDriver(FakeDriver):
    """A prompt whose search auto-selects its one hit (Haleon "How Did You Hear About Us?")."""

    def __init__(self, auto, prompt_results=None, undo_ok=True):
        super().__init__(prompt_results)
        self.auto, self.undo_ok, self.pills = auto, undo_ok, {}

    async def prompt_options(self, field, search):
        self.calls.append(("search", field.automation_id, search))
        hit = self.auto.get(field.automation_id, {}).get(search)
        if hit is not None:
            self.pills[field.automation_id] = hit
            raise AutoChosen(field.label, hit)
        return tuple(self.prompt_results.get(field.automation_id, ()))

    async def remove_pill(self, field, label):
        self.calls.append(("unpick", field.automation_id, label))
        if not self.undo_ok:
            raise FillError(f"Could not undo an automatic choice in '{field.label}'")
        self.pills.pop(field.automation_id, None)


HALEON_SOURCE = F("source--source", "How Did You Hear About Us?", "choice", (), True)
GIVEN = F("legalName--firstName", "Given Name(s)", required=True, value="JANE")


async def test_auto_selected_source_matching_rule_b_is_accepted_and_the_rest_filled():
    driver = AutoDriver({"source--source": {"Career Site": "Haleon Careers Site"}})
    out, _ = await run([HALEON_SOURCE, GIVEN], [E("First name", "Jane", ["given name s"], id=1)], driver=driver)
    assert out.unknown == () and out.unsupported is None and out.filled == (1,)
    assert driver.pills == {"source--source": "Haleon Careers Site"}
    assert ("unpick", "source--source", "Haleon Careers Site") not in driver.calls
    assert not [c for c in driver.calls if c[0] == "pick"]  # nothing re-searched or re-picked
    assert ("type", "legalName--firstName", "Jane") in driver.calls


async def test_auto_selected_wrong_source_is_undone_and_search_goes_on():
    driver = AutoDriver({"source--source": {"Career Site": "Agency Referral"}},
                        prompt_results={"source--source": ("Job Board - Naukri",)})
    out, _ = await run([HALEON_SOURCE], [], driver=driver)
    assert ("unpick", "source--source", "Agency Referral") in driver.calls and driver.pills == {}
    assert [c for c in driver.calls if c[0] == "pick"] == [("pick", "source--source", "Job Board - Naukri")]


async def test_auto_selected_wrong_source_with_nothing_else_is_asked():
    driver = AutoDriver({"source--source": {"Career Site": "Agency Referral"}})
    out, _ = await run([HALEON_SOURCE, GIVEN], [E("First name", "Jane", ["given name s"], id=1)], driver=driver)
    assert driver.pills == {} and [q.text for q in out.unknown] == ["How did you hear about us"]
    assert out.filled == () and not driver.fills()[1:]  # only the undo: nothing typed


async def test_failed_undo_is_unsupported():
    driver = AutoDriver({"source--source": {"Career Site": "Agency Referral"}}, undo_ok=False)
    out, _ = await run([HALEON_SOURCE, GIVEN], [E("First name", "Jane", ["given name s"], id=1)], driver=driver)
    assert out.unsupported == "Could not undo an automatic choice in 'How Did You Hear About Us?'"
    assert not [c for c in driver.calls if c[0] == "type"]


async def test_auto_selected_bank_answer_is_accepted_wrong_one_undone():
    study = F("education-1--fieldOfStudy", "Field of Study", "choice", required=True)
    entry = E("Field of study", "Computer Science", ["field of study"], "choice", id=2)
    driver = AutoDriver({study.automation_id: {"Computer Science": "Computer Science"}})
    out, _ = await run([study], [entry], driver=driver)
    assert out.filled == (2,) and out.unknown == () and not [c for c in driver.calls if c[0] in ("pick", "unpick")]

    driver = AutoDriver({study.automation_id: {"Computer Science": "Computer Engineering"}})
    out, _ = await run([study], [entry], driver=driver)
    assert ("unpick", study.automation_id, "Computer Engineering") in driver.calls and driver.pills == {}
    assert [q.text for q in out.unknown] == ["Field of study"] and out.filled == ()


async def test_existing_source_pill_is_left_alone():
    f = F("source--source", "How Did You Hear About Us?", "choice", (), True, "Haleon Careers Site")
    driver = AutoDriver({"source--source": {"Career Site": "Haleon Careers Site"}})
    out, _ = await run([f], [], driver=driver)
    assert driver.calls == [] and out == FillOutcome((), (), None)


# --- Round 7 (review): a prompt's single or automatic hit is taken only when it is exactly the answer ---

NEAR_MISSES = [
    ("education-1--degree", "Degree", "Masters", "Masters of Business Administration"),
    ("education-1--schoolName", "School or University", "Pune", "Pune University"),
    ("address--countryRegion", "Country/Territory", "India", "British Indian Ocean Territory"),
    ("education-1--fieldOfStudy", "Field of Study", "Computer", "Computer Science"),
]


@pytest.mark.parametrize("aid,label,answer,hit", NEAR_MISSES)
async def test_automatic_near_miss_is_undone_and_asked(aid, label, answer, hit):
    f = F(aid, label, "choice", (), True)
    driver = AutoDriver({aid: {answer: hit}})
    out, _ = await run([f], [E(question_text(f), answer, [question_text(f)], "choice", id=5)], driver=driver)
    assert ("unpick", aid, hit) in driver.calls and driver.pills == {} and out.filled == ()
    assert len(out.unknown) == 1


@pytest.mark.parametrize("aid,label,answer,hit", NEAR_MISSES)
async def test_single_search_result_near_miss_is_asked(aid, label, answer, hit):
    f = F(aid, label, "choice", (), True)
    driver = FakeDriver({aid: (hit,)})
    out, _ = await run([f], [E(question_text(f), answer, [question_text(f)], "choice", id=5)], driver=driver)
    assert not [c for c in driver.calls if c[0] == "pick"] and out.filled == () and len(out.unknown) == 1


async def test_automatic_or_single_hit_equal_up_to_case_and_spaces_is_taken():
    f = F("education-1--degree", "Degree", "choice", (), True)
    entry = E("Degree", "masters", ["degree"], "choice", id=5)
    driver = AutoDriver({"education-1--degree": {"masters": "Masters"}})
    out, _ = await run([f], [entry], driver=driver)
    assert out.filled == (5,) and not [c for c in driver.calls if c[0] == "unpick"]
    driver = FakeDriver({"education-1--degree": ("  Masters ",)})
    out, _ = await run([f], [entry], driver=driver)
    assert [c for c in driver.calls if c[0] == "pick"] == [("pick", "education-1--degree", "  Masters ")]



# --- Round 7 (live Haleon): dates asked as dates, common formats, section-qualified questions ---

WX_FROM = "Work Experience \u2014 From"


@pytest.mark.parametrize("raw,gran,want", [
    ("2023-07-07", "date", (7, 7, 2023)), ("07/07/2023", "date", (7, 7, 2023)), ("7 July 2023", "date", (7, 7, 2023)),
    ("7 Jul 2023", "date", (7, 7, 2023)), ("July 2023", "date", None), ("07/2023", "date", None),
    ("2023-07-07", "month", (7, 7, 2023)), ("7 July 2023", "month", (7, 7, 2023)), ("July 2023", "month", (1, 7, 2023)),
    ("Jul 2023", "month", (1, 7, 2023)), ("07/2023", "month", (1, 7, 2023)), ("7/2023", "month", (1, 7, 2023)),
    ("2023-07", "month", (1, 7, 2023)), ("2023", "month", None),
    ("2023", "year", (1, 1, 2023)), ("July 2023", "year", (1, 7, 2023)), ("2023-07-07", "year", (7, 7, 2023)),
    ("13/2023", "month", None), ("31/02/2023", "date", None), ("07/08", "month", None), ("sometime in 2023", "month", None),
    ("2023/07/07", "date", None), ("", "date", None),
])
def test_parse_date_answer(raw, gran, want):
    assert parse_date_answer(raw, gran) == want


@pytest.mark.parametrize("answer,want", [("7 July 2023", (7, 7, 2023)), ("July 2023", (1, 7, 2023)),
                                         ("2023-07", (1, 7, 2023)), ("07/2023", (1, 7, 2023))])
async def test_month_widget_fills_from_common_formats(answer, want):
    start = F("workExperience-4--startDate", "From", "date", ("month",), required=True)
    out, driver = await run([start], [E(WX_FROM, answer, [], id=4)])
    assert driver.calls == [("date", start.automation_id, *want)] and out.filled == (4,)


async def test_required_date_without_usable_answer_is_asked_with_its_granularity():
    start = F("workExperience-4--startDate", "From", "date", ("month",), required=True)
    out, driver = await run([start], [])
    assert out.unknown == (Question(WX_FROM, "date", ("month",)),) and out.unsupported is None
    out, driver = await run([start], [E(WX_FROM, "sometime in 2023", [])])
    assert out.unknown == (Question(WX_FROM, "date", ("month",)),) and out.unsupported is None and driver.calls == []
    year = F("education-1--lastYearAttended", "To", "date", ("year",), required=True)
    out, _ = await run([year], [])
    assert out.unknown == (Question("Education \u2014 To", "date", ("year",)),)


async def test_repeating_section_questions_are_qualified():
    wx = F("workExperience-4--startDate", "From", "date", ("month",), required=True)
    edu = F("education-1--firstYearAttended", "From", "date", ("year",), required=True)
    title = F("workExperience-4--jobTitle", "Job Title", required=True)
    bare = [E("From", "2023-07-07", ["from"], id=1), E("Job Title", "Analyst", ["job title"], id=2)]
    out, driver = await run([wx, edu, title], bare)
    assert driver.calls == [] and [q.text for q in out.unknown] == [WX_FROM, "Education \u2014 From",
                                                                    "Work Experience \u2014 Job Title"]
    qualified = [E(WX_FROM, "2023-07-07", [], id=3), E("Education \u2014 From", "2015", [], id=4),
                 E("Work Experience \u2014 Job Title", "Analyst", [], id=5)]
    out, driver = await run([wx, edu, title], qualified)
    assert out.unknown == () and set(out.filled) == {3, 4, 5}
    assert ("date", wx.automation_id, 7, 7, 2023) in driver.calls and ("date", edu.automation_id, 1, 1, 2015) in driver.calls


async def test_legacy_bare_from_with_work_experience_alias_fills_only_work_experience():
    wx = F("workExperience-4--startDate", "From", "date", ("month",), required=True)
    edu = F("education-1--firstYearAttended", "From", "date", ("year",), required=True)
    legacy = [E("From", "2023-07-07", ["from", WX_FROM], id=1)]  # what ensure_defaults gives an old entry
    out, driver = await run([wx], legacy)
    assert driver.calls == [("date", wx.automation_id, 7, 7, 2023)] and out.filled == (1,)
    out, driver = await run([edu], legacy)
    assert driver.calls == [] and [q.text for q in out.unknown] == ["Education \u2014 From"]


async def test_bank_keyed_fields_in_repeating_sections_stay_unqualified():
    degree = F("education-1--degree", "Degree", "choice", DEGREES, True)
    out, driver = await run([degree], [E("Degree", "Bachelors", ["degree"], "choice", id=7)])
    assert driver.calls == [("choose", degree.automation_id, "Bachelors")]


# --- Round 9 (live Haleon): a resumed draft skipped Autofill, so Resume/CV is empty and required ---

RESUME_CV = F("resumeAttachments--attachments", "Upload a file (5MB max)", "file", (), True, "", "Resume/CV")
COVER = F("coverLetter--attachments", "Cover Letter", "file", (), True, "", "Cover Letter")


async def run_files(fields, entries=(), resume="/r/Resume.pdf", company="Haleon"):
    driver = FakeDriver()
    step = StepView("My Experience", tuple(fields), False)
    out = await fill_step(driver, step, AnswerBank(list(entries)), no_sleep, company=company, resume=resume)
    return out, driver


async def test_empty_required_resume_field_gets_the_resume():
    out, driver = await run_files([RESUME_CV])
    assert out == FillOutcome((), (), None)
    assert driver.calls == [("attach", "resumeAttachments--attachments", "/r/Resume.pdf")]


async def test_resume_field_found_by_section_name_too():
    f = F("attachments-7--attachments", "Upload a file", "file", (), True, "", "Resume/CV")
    out, driver = await run_files([f])
    assert out.unsupported is None and driver.calls == [("attach", f.automation_id, "/r/Resume.pdf")]


async def test_resume_field_already_attached_or_optional_is_left_alone():
    attached = F(RESUME_CV.automation_id, RESUME_CV.label, "file", (), True, "Resume.pdf", "Resume/CV")
    optional = F(RESUME_CV.automation_id, RESUME_CV.label, "file", (), False, "", "Resume/CV")
    for f in (attached, optional):
        out, driver = await run_files([f])
        assert out == FillOutcome((), (), None) and driver.calls == []


async def test_another_required_file_is_unsupported_and_nothing_is_attached():
    out, driver = await run_files([RESUME_CV, COVER])
    assert out.unsupported == "Haleon asks for another file: 'Cover Letter'"
    assert driver.calls == []
    optional = F("coverLetter--attachments", "Cover Letter", "file", (), False, "", "Cover Letter")
    out, driver = await run_files([optional])
    assert out == FillOutcome((), (), None) and driver.calls == []


async def test_resume_is_not_attached_while_another_answer_is_unknown():
    school = F("education-1--schoolName", "School or University", required=True)
    out, driver = await run_files([RESUME_CV, school])
    assert out.unknown and out.unsupported is None
    assert driver.calls == []


async def test_no_resume_path_is_unsupported():
    out, driver = await run_files([RESUME_CV], resume=None)
    assert out.unsupported == "Could not attach the resume" and driver.calls == []


# --- Round 11 (owner decision 2026-12-08): the owner's current job is Work Experience 1 ---

WX = "Work Experience"
CUR_Q = "Work Experience \u2014 I currently work here"


def cur(n=1, ticked=False):
    return F(f"workExperience-{n}--currentlyWorkHere", "I currently work here", "checkbox", (), False,
             "true" if ticked else "", WX)


def wx_date(n, key, label):
    return F(f"workExperience-{n}--{key}", label, "date", ("month",), True, "", WX)


def wx_bank(current="Yes", to="12/2026"):
    entries = [E(CUR_Q, current, id=61), E("Work Experience \u2014 From", "07/2023", id=62)]
    if to:
        entries.append(E("Work Experience \u2014 To", to, id=63))
    return entries


async def run_wx(fields, entries):
    driver = FakeDriver()
    out = await fill_step(driver, StepView("My Experience", tuple(fields), False), AnswerBank(entries), no_sleep,
                          company="Haleon")
    return out, driver


def test_currently_work_here_is_a_profile_question_not_consent():
    assert not is_consent(cur())
    assert question_text(cur(), StepView("My Experience", (cur(),), False), "Haleon") == CUR_Q
    other = F("workExperience-1--agree", "I confirm this is accurate", "checkbox", (), True, "", WX)
    assert is_consent(other)
    elsewhere = F("currentlyWorkHere", "I currently work here", "checkbox", (), False, "", "Questions")
    assert is_consent(elsewhere)
    assert is_consent(F("termsAndConditions--accept", "I agree", "checkbox", (), True, "", "Terms"))


async def test_current_job_ticks_the_box_and_leaves_to_for_the_reread():
    fields = [cur(), wx_date(1, "startDate", "From"), wx_date(1, "endDate", "To")]
    out, driver = await run_wx(fields, wx_bank())
    assert driver.calls == [("check", "workExperience-1--currentlyWorkHere"),
                            ("date", "workExperience-1--startDate", 1, 7, 2023)]
    assert out == FillOutcome((61, 62), (), None, reread=True)


async def test_ticked_box_with_to_still_required_asks_for_to():
    fields = [cur(ticked=True), wx_date(1, "startDate", "From"), wx_date(1, "endDate", "To")]
    out, driver = await run_wx(fields, wx_bank())  # even with a saved To: never guessed for a current job
    assert driver.calls == []
    assert out == FillOutcome((), (Question("Work Experience \u2014 To", "date", ("month",)),), None)


async def test_ticked_box_and_to_gone_fills_the_rest():
    out, driver = await run_wx([cur(ticked=True), wx_date(1, "startDate", "From")], wx_bank(to=""))
    assert driver.calls == [("date", "workExperience-1--startDate", 1, 7, 2023)]
    assert out == FillOutcome((62,), (), None)


@pytest.mark.parametrize("answer", ["No", None])
async def test_not_current_leaves_the_box_and_fills_to(answer):
    fields = [cur(), wx_date(1, "startDate", "From"), wx_date(1, "endDate", "To")]
    entries = [e for e in wx_bank(current=answer or "x") if answer or e.id != 61]
    out, driver = await run_wx(fields, entries)
    assert driver.calls == [("date", "workExperience-1--startDate", 1, 7, 2023),
                            ("date", "workExperience-1--endDate", 1, 12, 2026)]
    assert out.unsupported is None and out.unknown == () and not out.reread


async def test_only_the_first_work_experience_entry_is_current():
    out, driver = await run_wx([cur(7), cur(5), cur(9)], wx_bank(to=""))
    assert driver.calls == [("check", "workExperience-5--currentlyWorkHere")]
    assert out.reread


# --- TVH: the saved answer is not an option of this tenant's searchable list ---

class SearchDriver(AutoDriver):
    """Results depend on the search text; `auto` maps a search to the hit it selects by itself."""

    def __init__(self, by_search, auto=None):
        super().__init__({"education-1--fieldOfStudy": auto or {}})
        self.by_search = by_search

    async def prompt_options(self, field, search):
        hit = self.auto.get(field.automation_id, {}).get(search)
        if hit is not None:
            return await super().prompt_options(field, search)
        self.calls.append(("search", field.automation_id, search))
        return tuple(self.by_search.get(search, ()))


TVH_STUDY = F("education-1--fieldOfStudy", "Field of Study", "choice", required=True)
CS = [E("Field of study", "Computer Science", ["field of study"], "choice")]


async def test_no_result_for_the_saved_answer_offers_the_lists_own_options():
    driver = SearchDriver({"Computer": ("Computer and Information Sciences", "Computer Engineering")})
    out, _ = await run([TVH_STUDY], CS, driver)
    assert [c[2] for c in driver.calls if c[0] == "search"] == ["Computer Science", "Computer"]
    assert driver.fills() == []
    assert out.unknown == (Question("Field of study", "choice",
                                    ("Computer and Information Sciences", "Computer Engineering")),)


async def test_a_wrong_automatic_pick_is_undone_and_offered_with_the_others():
    driver = SearchDriver({"Computer": ("Computer Engineering",)},
                          auto={"Computer Science": "Computer Science and Engineering"})
    out, _ = await run([TVH_STUDY], CS, driver)
    assert ("unpick", "education-1--fieldOfStudy", "Computer Science and Engineering") in driver.calls
    assert out.unknown == (Question("Field of study", "choice",
                                    ("Computer Science and Engineering", "Computer Engineering")),)


async def test_a_one_word_answer_with_no_result_is_still_asked_as_text():
    driver = SearchDriver({})
    out, _ = await run([TVH_STUDY], [E("Field of study", "Biology", ["field of study"], "choice")], driver)
    assert [c[2] for c in driver.calls if c[0] == "search"] == ["Biology"]
    assert out.unknown == (Question("Field of study", "text", ()),)


# --- B1 / B2 helpers ---

def test_source_leaf_follows_decision_b_then_other():
    from jobapp.portals.workday.form import source_leaf
    assert source_leaf(("Career Builder", "LinkedIn corporate page", "Other")) == "LinkedIn corporate page"
    assert source_leaf(("Career Builder", "Others (please specify)")) == "Others (please specify)"
    assert source_leaf(("Alumni Network", "Glassdoor", "Indeed", "Twitter")) == "Indeed"  # Salesforce: a common job site
    assert source_leaf(("Alumni Network", "Social Media")) == "Social Media"
    # never one that claims a person, an event or an agency
    assert source_leaf(("Employee Referral", "Invited by a Salesforce Recruiter", "Equality Event", "Twitter")) is None


def test_require_fields_marks_only_the_named_optional_fields():
    from jobapp.portals.workday.form import require_fields
    a = FieldView("q1", "Are you located in US?", "choice", ("Yes", "No"), False, "")
    b = FieldView("q2", "Postal Code", "text", (), False, "")
    c = FieldView("q3", "City", "text", (), True, "Pune")
    step, found = require_fields(StepView("My Information", (a, b, c), False), ["are you located in US?", "City"])
    assert found == 1  # City is already required and filled
    assert require_fields(StepView("My Information", (replace(c, value=""),), False), ["City"])[1] == 1  # still empty
    assert [f.required for f in step.fields] == [True, False, True]
