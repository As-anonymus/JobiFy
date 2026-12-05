"""Pure tests for the Workday step engine: the decisions fill_step makes, against a fake driver.

The fake driver records every DOM action. It has no navigation method at all, mirroring the real
driver: fill_step never clicks Next / Save and Continue / Submit (one `pageFooterNextButton`).
"""
import itertools

import pytest

from jobapp.answers import AnswerBank, Question
from jobapp.models import AnswerEntry
from jobapp.portals.workday.form import (
    FieldView, FillOutcome, StepView, fill_step, national_number, parse_date,
)
from helpers import no_sleep

_ids = itertools.count(100)


def E(label, answer, aliases=(), kind="text", id=None):
    return AnswerEntry(id=id if id is not None else next(_ids), label=label, answer=answer,
                       aliases=list(aliases), kind=kind)


def F(aid, label, kind="text", options=(), required=False, value=""):
    return FieldView(aid, label, kind, tuple(options), required, value)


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

    async def check(self, field):
        self.calls.append(("check", field.automation_id))

    async def set_date(self, field, day, month, year):
        self.calls.append(("date", field.automation_id, day, month, year))

    def fills(self):
        return [c for c in self.calls if c[0] != "search"]


async def run(fields, entries, driver=None, title="My Information"):
    driver = driver or FakeDriver()
    out = await fill_step(driver, StepView(title, tuple(fields), False), AnswerBank(entries), no_sleep)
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
        Question(BACKGROUND, "choice", ("Yes", "No")),
        Question("School or University", "text", ()),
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
    hear = E("How did you hear about us", "Company Career Site", ["how did you hear about us"], "choice", id=7)
    out, driver = await run([SOURCE], [hear])
    assert driver.calls == [("choose", "source--source", "Company Career Site")]
    assert out == FillOutcome((7,), (), None)

    hear.answer = "A friend on LinkedIn"  # matches no option: ask the owner, with the real options
    out, driver = await run([SOURCE], [hear])
    assert driver.calls == []
    assert out.unknown == (Question("How did you hear about us", "choice", SOURCES),)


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


async def test_address_set_from_bank_when_saved():
    entries = [E("Address line 1", "12 MG Road", ["address line 1", "address"], id=1),
               E("City", "Pune", ["city"], id=2), E("Postal code", "411001", ["postal code"], id=3)]
    out, driver = await run([ADDR1, CITY, POSTAL], entries)
    assert driver.calls == [("type", ADDR1.automation_id, "12 MG Road"), ("type", CITY.automation_id, "Pune"),
                            ("type", POSTAL.automation_id, "411001")]
    assert out.filled == (1, 2, 3)


async def test_optional_address_cleared_when_bank_blank_never_invented():
    entries = [E("Address line 1", "", ["address line 1", "address"]), E("City", "", ["city"]),
               E("Postal code", "", ["postal code"])]
    out, driver = await run([ADDR1, CITY, POSTAL], entries)
    assert driver.calls == [("clear", ADDR1.automation_id), ("clear", CITY.automation_id)]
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
    ("", ""),
])
def test_national_number_strips_country_code_trunk_zero_and_punctuation(raw, want):
    assert national_number(raw, ("91",)) == want


def test_national_number_refuses_what_it_cannot_strip():
    assert national_number("+44 20 7946 0000", ("91",)) is None  # another country's code
    assert national_number("+91 98765 43210", ()) is None  # no code known to strip
    assert national_number("<phoneNumber>", ("91",)) is None  # not a phone number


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
        ("choose", source.automation_id, "Job Advert/Job Board"),
    ]
    assert out == FillOutcome((1, 2, 3, 4), (), None)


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

async def test_honeypot_and_file_never_touched():
    fields = [F("beecatcher", "Enter website. This input is for robots only", required=True),
              F("resumeAttachments--attachments", "Upload a file (5MB max)", "file", required=True)]
    out, driver = await run(fields, [E("Enter website", "x", ["enter website"]),
                                     E("Upload a file", "x", ["upload a file"])])
    assert driver.calls == [] and out == FillOutcome((), (), None)


# --- consent / acknowledgement / disclosure ---

AGREE = F("termsAndConditions--acceptTermsAndAgreements", "Terms and Conditions: I agree", "checkbox", required=True)


async def test_consent_checkbox_only_from_exact_saved_answer():
    near = E("I agree to the terms and conditions", "Yes", ["i agree to the terms and conditions"], "choice")
    out, driver = await run([AGREE], [near])
    assert driver.calls == [] and out.unknown == (Question("Terms and Conditions: I agree", "choice", ("Yes", "No")),)

    exact = E("Terms and Conditions: I agree", "Yes", ["terms and conditions i agree"], "choice", id=9)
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
               E("Background check", "Yes", ["background check"], "choice")]
    out, driver = await run([ack, bg], entries)
    assert driver.calls == []
    assert out.unknown == (Question(NO_AI, "choice", ("Yes", "No")), Question(BACKGROUND, "choice", ("Yes", "No")))
    saved = [E(NO_AI, "Yes", [], "choice", id=1), E(BACKGROUND, "Yes", [], "choice", id=2)]
    out, driver = await run([ack, bg], saved)
    assert driver.calls == [("choose", ack.automation_id, "Yes"), ("choose", bg.automation_id, "Yes")]


# --- dates, multi, kinds ---

@pytest.mark.parametrize("raw,want", [("15/06/2020", (15, 6, 2020)), ("2020-06-15", (15, 6, 2020)),
                                      ("June 2020", None), ("31/02/2020", None), ("", None)])
def test_parse_date(raw, want):
    assert parse_date(raw) == want


async def test_date_filled_only_from_parseable_bank_value():
    start = F("workExperience-1--startDate", "From", "date", required=True)
    out, driver = await run([start], [E("From", "2020-06-15", ["from"], id=4)])
    assert driver.calls == [("date", start.automation_id, 15, 6, 2020)] and out.filled == (4,)
    out, driver = await run([start, AGREE], [E("From", "June 2020", ["from"]),
                                             E("Terms and Conditions: I agree", "Yes", [], "choice")])
    assert driver.calls == [] and out.unsupported and "From" in out.unsupported


async def test_required_multi_select_is_unsupported():
    skills = F("skills--skills", "Type to Add Skills", "multi", required=True)
    out, driver = await run([skills], [E("Skills", "Python", ["type to add skills"])])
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


# --- R17: consent / terms / acknowledgement wording differs per company: exact saved answer only ---

ACME_TERMS = ("Terms and Conditions: By checking this box, I consent to my disclosed data being stored and used "
              "as described above for this application. I agree")
GLOBEX_TERMS = ("Terms and Conditions: I have read and accept the Globex candidate privacy notice and agree to "
                "its terms. I agree")


async def test_r17_consent_saved_for_one_company_does_not_answer_another_wording():
    acme = E(ACME_TERMS, "Yes", [], "choice", id=11)
    globex_box = F("termsAndConditions--acceptTermsAndAgreements", GLOBEX_TERMS, "checkbox", required=True)
    out, driver = await run([globex_box], [acme])
    assert driver.calls == [] and out.unknown == (Question(GLOBEX_TERMS, "choice", ("Yes", "No")),)

    # Nearly the same wording (one filler word more): the regular matcher would take it, R17 does not.
    near = ACME_TERMS.replace("I consent", "I kindly consent")
    assert AnswerBank([acme]).resolve(Question(near, "choice", ("Yes", "No"))) is not None
    near_box = F("termsAndConditions--acceptTermsAndAgreements", near, "checkbox", required=True)
    out, driver = await run([near_box], [acme])
    assert driver.calls == [] and out.unknown == (Question(near, "choice", ("Yes", "No")),)

    acme_box = F("termsAndConditions--acceptTermsAndAgreements", ACME_TERMS, "checkbox", required=True)
    out, driver = await run([acme_box], [acme])
    assert driver.calls == [("check", acme_box.automation_id)] and out.filled == (11,)


async def test_r17_consent_question_ignores_alias_subset_and_fuzzy_matches():
    text = "Do you accept the privacy notice?"
    field = F("primaryQuestionnaire--q1", text, "choice", ("Yes", "No"), True)
    subset = E("Privacy notice", "Yes", ["accept the privacy notice"], "choice")  # covers every content word
    fuzzy = E("Do you accept the privacy notices", "Yes", [], "choice")
    for entry in (subset, fuzzy):
        assert AnswerBank([entry]).resolve(Question(text, "choice", ("Yes", "No"))) is not None  # regular match
        out, driver = await run([field], [entry])
        assert driver.calls == [] and out.unknown == (Question(text, "choice", ("Yes", "No")),)
    out, driver = await run([field], [E("Do you accept the privacy notice", "Yes", [], "choice", id=4)])
    assert driver.calls == [("choose", field.automation_id, "Yes")] and out.filled == (4,)


async def test_r17_normal_question_still_uses_regular_matcher():
    notice = F("primaryQuestionnaire--q2", "What is your notice period?", "text", required=True)
    worked = F("primaryQuestionnaire--q3", WORKED_HERE + " ", "choice", ("Yes", "No"), True)
    entries = [E("Notice period", "30 days", ["notice period", "how soon can you join"], id=1),
               E(WORKED_HERE.rstrip("?"), "No", [], "choice", id=2)]  # fuzzy, not exact
    out, driver = await run([notice, worked], entries)
    assert driver.calls == [("type", notice.automation_id, "30 days"), ("choose", worked.automation_id, "No")]
    assert out.filled == (1, 2)
