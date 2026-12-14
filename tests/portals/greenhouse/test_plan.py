import copy
import json
from pathlib import Path

from jobapp.answers import AnswerBank
from jobapp.models import AnswerEntry
from jobapp.portals.greenhouse.plan import COVER_LETTER_REQUIRED, Fill, plan_answers

QS = json.loads((Path(__file__).parents[2] / "fixtures/greenhouse/job_questions.json").read_text())
RESUME = Path("/tmp/resume.pdf")
EMAIL = "owner@example.com"


def bank(**answers):
    rows = {"First name": "Asha", "Last name": "Rao", "Phone number": "9000000000", "LinkedIn URL": "https://linkedin.com/in/asha",
            "Notice period": "30 days", "Total experience (years)": "7", "Current location": "Bengaluru", **answers}
    return AnswerBank([AnswerEntry(id=i, label=k, aliases=[], kind="text", answer=v, sensitive=False)
                       for i, (k, v) in enumerate(rows.items(), start=1)])


def by_id(plan):
    return {f.field_id: f for f in plan.fills}


def test_standard_fields_resume_and_bank_answers():
    plan = plan_answers(QS, bank(**{"How many years of experience do you have?": "6 years or more",
                                    "Why do you want to join Globex?": "Data work", "Country": "India"}), RESUME, EMAIL)
    f = by_id(plan)
    assert (f["first_name"].value, f["last_name"].value, f["email"].value, f["phone"].value) == ("Asha", "Rao", EMAIL, "9000000000")
    assert f["resume"] == Fill("resume", "file", str(RESUME), "Resume/CV")
    assert f["question_101"].value == "https://linkedin.com/in/asha"
    assert f["question_102"].value == "30 days"
    assert f["question_103"] == Fill("question_103", "choice", "6 years or more", "How many years of experience do you have?")
    assert f["location"].kind == "location" and f["location"].value == "Bengaluru"
    assert "resume_text" not in f and "cover_letter" not in f and "latitude" not in f and "preferred_name" not in f
    assert plan.unknown == () and plan.blocker is None
    assert set(plan.used_entry_ids) >= {1, 2, 3}


def test_a_required_question_the_bank_cannot_answer_is_asked_with_its_options():
    plan = plan_answers(QS, bank(Country="India"), RESUME, EMAIL)
    asked = {q.text: q for q in plan.unknown}
    assert set(asked) == {"How many years of experience do you have?", "Why do you want to join Globex?"}
    assert asked["How many years of experience do you have?"].kind == "choice"
    assert asked["How many years of experience do you have?"].options == ("Less than 6 years", "6 years or more")
    assert asked["Why do you want to join Globex?"].kind == "text"
    assert "question_106" not in by_id(plan)  # optional and unknown: left blank


def test_multi_select_maps_to_the_api_options():
    plan = plan_answers(QS, bank(**{"Which tools do you use?": "python, spark"}), RESUME, EMAIL)
    assert by_id(plan)["question_104[]"] == Fill("question_104[]", "multi", ("Python", "Spark"), "Which tools do you use?")


def test_a_required_cover_letter_blocks():
    qs = copy.deepcopy(QS)
    next(q for q in qs["questions"] if q["label"] == "Cover Letter")["required"] = True
    assert plan_answers(qs, bank(), RESUME, EMAIL).blocker == COVER_LETTER_REQUIRED


def test_a_required_upload_other_than_the_resume_blocks():
    qs = copy.deepcopy(QS)
    qs["questions"].append({"label": "Portfolio", "required": True, "fields": [{"name": "question_9", "type": "input_file", "values": []}]})
    assert plan_answers(qs, bank(), RESUME, EMAIL).blocker == "Greenhouse asks for a file upload: Portfolio"


def test_demographic_questions_only_from_the_bank():
    assert "demographic_501" not in by_id(plan_answers(QS, bank(), RESUME, EMAIL))
    plan = plan_answers(QS, bank(Gender="I prefer not to say"), RESUME, EMAIL)
    assert by_id(plan)["demographic_501"] == Fill("demographic_501", "choice", "I prefer not to say", "Gender")


def test_missing_name_in_the_bank_is_asked():
    rows = bank(**{"First name": ""})
    assert "First Name" in {q.text for q in plan_answers(QS, rows, RESUME, EMAIL).unknown}


def test_the_phone_country_comes_from_the_bank():
    assert by_id(plan_answers(QS, bank(Country="India"), RESUME, EMAIL))["country"] == Fill("country", "choice", "India", "Country")
    missing = plan_answers(QS, bank(), RESUME, EMAIL)  # asked before the page is opened, never skipped silently
    assert "country" not in by_id(missing) and "Country" in [q.text for q in missing.unknown]


def test_a_country_saved_as_a_choice_answer_is_used_as_written():
    # Workday saved "Country" as a choice; the phone's country picker has no options in Greenhouse's API.
    b = AnswerBank([AnswerEntry(id=1, label="Country", aliases=["country"], kind="choice", answer="India", sensitive=False),
                    AnswerEntry(id=2, label="Country phone code", aliases=["country phone code"], kind="text",
                                answer="India (+91)", sensitive=False)])
    p = plan_answers(QS, b, RESUME, EMAIL)
    assert by_id(p)["country"] == Fill("country", "choice", "India", "Country") and 1 in p.used_entry_ids


def test_the_country_phone_code_answer_is_the_fallback():
    b = AnswerBank([AnswerEntry(id=2, label="Country phone code", aliases=["country phone code"], kind="text",
                                answer="India (+91)", sensitive=False)])
    assert by_id(plan_answers(QS, b, RESUME, EMAIL))["country"].value == "India"
