"""Six common yes/no topics, recognised in any wording and answered as the owner confirmed once."""
import pytest

from jobapp import topics as T
from jobapp.answers import AnswerBank, Question
from jobapp.history import History, Work

YN = ("Yes", "No")


@pytest.mark.parametrize("text,key", [
    ("Are you legally authorized to work in the country where this job is located?", "right_to_work"),
    ("Do you have the legal right to work in the country where you are applying to work?", "right_to_work"),
    ("Are you legally eligible to work in India?", "right_to_work"),
    ("Will you now or in the future require sponsorship for employment visa status?", "sponsorship"),
    ("Do you require visa sponsorship to work in this location? Please note you will not be excluded.", "sponsorship"),
    ("Have you previously worked for this organization? If Yes, please answer the questions below.", "worked_here"),
    ("Were you ever employed by Genpact?", "worked_here"),
    ("Please let us know if you’ve worked for us before. If you’re already an employee, apply through Jobs Hub", "worked_here"),
    ("Do you have any relatives working at Genpact?", "relatives"),
    ("Are you subject to any non-compete or non-solicitation restrictions at your current employer?", "non_compete"),
    ("Are you at least 18 years of age?", "adult"),
    ("Are you 18 years of age or older?", "adult"),
])
def test_the_topic_is_recognised_in_other_words(text, key):
    assert T.topic_of(text, "India") == key


@pytest.mark.parametrize("text", [
    "Are you legally authorized to work in the United States?",  # another country
    "Will you need sponsorship to work in the UK?",
    "Are you authorized to work in the country you reside?",
    "Are you authorized to work in this country without sponsorship?",  # the opposite answer
    "Are you able to work in the job's country without needing a visa sponsorship?",
    "Do you, now or in the future, require a work permit, visa, or additional right to work support for the country?",
    "Are you under 18 years of age?",
    "Have you applied to Genpact before?",
    "Have you been employed by KPMG in the past 18 months?",
    "Have you previously been employed by or received an offer from Flexera?",
    "Have you worked with Hugging Face Transformers, PyTorch, PEFT and TRL?",
    "How many years of relevant work experience related to this position do you have?",
    "Do you have any family members employed by a government agency?",
    "Do you have family or a close personal relationship with anyone at Sabre?",
    "Are you willing to sign a non-compete agreement?",
    "Have you ever worked for us? Are you a current contractor?",  # two questions in one
    "Do you have a valid passport?", "Notice period", "",
])
def test_a_different_question_has_no_topic(text):
    assert T.topic_of(text, "India") is None


def bank(answers, company="Genpact", place="Pune, Maharashtra, India", work=("Acme Labs",), country="India"):
    h = History(work=tuple(Work("Engineer", c) for c in work))
    return AnswerBank([], h, T.Topics(answers, company, place, country))


ALL = {"right_to_work": "Yes", "sponsorship": "No", "worked_here": "No", "relatives": "No", "non_compete": "No", "adult": "Yes"}
AUTH = "Are you legally authorized to work in the country where this job is located?"
WORKED = "Were you ever employed by Genpact?"


def said(b, text, options=YN, kind="choice"):
    r = T.resolve(b, Question(text, kind, options))
    return r.value if r else None


def test_only_a_confirmed_topic_is_answered():
    assert said(bank(ALL), AUTH) == "Yes" and said(bank({}), AUTH) is None
    assert T.resolve(bank(ALL), Question(AUTH, "choice", YN)).entry_id is None


def test_only_plain_yes_no_choices_are_answered():
    assert said(bank(ALL), AUTH, ("No", "Yes", "Prefer not to say")) == "Yes"
    assert said(bank(ALL), AUTH, ("I am a citizen", "I have a permit")) is None
    assert said(bank(ALL), AUTH, (), "text") is None


@pytest.mark.parametrize("place,ok", [
    ("Bengaluru", True), ("IND Bengaluru - Technology Campus", True), ("Pune/Pimpri-Chinchwad Area", True), ("Remote, India", True),
    ("2 Locations", False), ("", False), ("London", False), ("Bengaluru, India; London, United Kingdom", False),
    ("Indiana, USA", False), ("Salem, Oregon", False)])
def test_work_rights_only_for_a_job_clearly_in_the_owners_country(place, ok):
    assert (said(bank(ALL, place=place), AUTH) == "Yes") is ok
    assert (said(bank(ALL, place=place), "Do you require visa sponsorship?") == "No") is ok


def test_a_question_naming_the_owners_country_needs_no_location():
    assert said(bank(ALL, place=""), "Are you legally authorized to work in India?") == "Yes"


def test_the_owners_country_may_be_another_one():
    assert said(bank(ALL, place="Dublin, Ireland", country="Ireland"), AUTH) == "Yes"
    assert said(bank(ALL, place="Pune", country="Ireland"), AUTH) is None
    assert said(bank(ALL, country=""), AUTH) is None


def test_worked_here_is_checked_against_the_saved_work():
    assert said(bank(ALL), WORKED) == "No"
    assert said(bank(ALL, work=()), WORKED) is None  # nothing to check against
    assert said(bank(ALL, work=("Genpact India Pvt Ltd",)), WORKED) is None  # worked there: the owner answers
    group = "Have you previously worked for Global Payments, TSYS, Heartland Payments or Worldpay?"
    assert said(bank(ALL, company="Tsys Global Solutions"), group) == "No"
    assert said(bank(ALL, company="Tsys Global Solutions", work=("Worldpay",)), group) is None


def test_a_question_about_a_third_company_is_asked():
    assert said(bank(ALL, company="Walmart"), "Have you previously worked for Workday as an employee?") is None
    assert said(bank(ALL, company="Walmart"), "Do you have any relatives working at Ernst & Young?") is None
    assert said(bank(ALL, company="Walmart"), "Have you ever worked for us?") == "No"


def test_confirming_loading_and_forgetting(session, make_job):
    from jobapp.models import AnswerEntry
    session.add(AnswerEntry(label="Country", answer="India", aliases=[], kind="choice"))
    T.confirm(session, "adult", "Yes")
    T.confirm(session, "adult", "yes")
    session.commit()
    job = make_job(company="Genpact", location_text="Pune")
    got = T.load(session, job)
    assert (got.answers, got.company, got.place, got.country) == ({"adult": "Yes"}, "Genpact", "Pune", "India")
    T.confirm(session, "adult", "")
    session.commit()
    assert T.load(session, job).answers == {}
    with pytest.raises(ValueError):
        T.confirm(session, "salary", "Yes")
    with pytest.raises(ValueError):
        T.confirm(session, "adult", "maybe")
