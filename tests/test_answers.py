import itertools

from sqlalchemy import select

from jobapp.answers import AnswerBank, Question, Resolved, record_answer
from jobapp.models import AnswerEntry, ensure_defaults


_ids = itertools.count(1)


def E(label, answer="x", aliases=(), kind="text", id=None):
    return AnswerEntry(id=id if id is not None else next(_ids), label=label, answer=answer,
                       aliases=list(aliases), kind=kind)


def test_alias_hit_longest_wins():
    bank = AnswerBank([
        E("Current CTC", "10", ["current ctc", "ctc"], "number", id=1),
        E("Expected CTC", "20", ["expected ctc"], "number", id=2),
    ])
    r = bank.resolve(Question("What is your expected CTC?"))
    assert r.entry_id == 2 and r.value == "20"


def test_fuzzy_label_match_at_90():
    bank = AnswerBank([E("Preferred work location", "Pune")])
    assert bank.resolve(Question("Preferred work locations")).value == "Pune"
    assert bank.resolve(Question("Favourite colour")) is None


def test_blank_answer_never_resolves():
    bank = AnswerBank([E("Notice period", "  ", ["notice period"])])
    assert bank.resolve(Question("Notice period?")) is None


def test_number_requires_numeric():
    bank = AnswerBank([E("Current CTC", "ten lakhs", ["current ctc"], "number")])
    assert bank.resolve(Question("Current CTC")) is None
    bank = AnswerBank([E("Current CTC", "12.5", ["current ctc"], "number")])
    assert bank.resolve(Question("Current CTC")).value == "12.5"


def test_choice_maps_exact_yes_no_and_fuzzy():
    opts = ("Immediate joiner", "15 days", "30 days")
    bank = AnswerBank([E("Joining", "Immediate", ["joining"], "choice")])
    assert bank.resolve(Question("Joining", "choice", opts)).value == "Immediate joiner"
    bank = AnswerBank([E("Relocate", "yes", ["relocate"], "yes_no")])
    assert bank.resolve(Question("Willing to relocate?", "choice", ("Yes", "No"))).value == "Yes"
    bank = AnswerBank([E("Relocate", "N", ["relocate"], "yes_no")])
    assert bank.resolve(Question("Willing to relocate?", "choice", ("Yes", "No"))).value == "No"
    bank = AnswerBank([E("Relocate", "30 DAYS", ["relocate"], "choice")])
    assert bank.resolve(Question("relocate", "choice", opts)).value == "30 days"


def test_choice_no_close_option_is_unknown():
    bank = AnswerBank([E("Joining", "Banana", ["joining"], "choice")])
    assert bank.resolve(Question("Joining", "choice", ("Immediate joiner", "30 days"))) is None


def test_multi_all_parts_or_none():
    bank = AnswerBank([E("Skills", "Python, SQL", ["skills"])])
    opts = ("Python", "SQL", "Java")
    assert bank.resolve(Question("Skills", "multi", opts)).value == ("Python", "SQL")
    bank = AnswerBank([E("Skills", "Python, Cobol", ["skills"])])
    assert bank.resolve(Question("Skills", "multi", opts)) is None


def test_record_answer_fills_seeded_entry(session):
    q = Question("What is your expected CTC?", "number")
    entry = record_answer(session, q, "30")
    assert entry.label == "Expected CTC" and entry.answer == "30"
    assert entry.aliases == ["expected ctc", "expected salary", "expected annual ctc"]
    entry2 = record_answer(session, Question("Expected remuneration"), "x")
    assert entry2.label == "Expected remuneration"
    assert session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Current CTC")).answer == ""


def test_record_answer_does_not_fill_seed_for_a_question_with_more_in_it(session):
    # "variable" is not covered by the "expected ctc" alias, so the blank seed stays blank.
    entry = record_answer(session, Question("Expected CTC variable component?", "number"), "30")
    assert entry.label == "Expected CTC variable component?" and entry.aliases == ["expected ctc variable component"]
    assert session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Expected CTC")).answer == ""


def test_seed_once(session):
    count = len(session.scalars(select(AnswerEntry)).all())
    assert count == 22
    ensure_defaults(session)
    assert len(session.scalars(select(AnswerEntry)).all()) == 22
    cur = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Current CTC"))
    assert cur.sensitive and cur.kind == "number" and cur.answer == ""


def _seeded(session):
    return AnswerBank(list(session.scalars(select(AnswerEntry))))


def test_vague_questions_return_none(session):
    for e in session.scalars(select(AnswerEntry)):
        e.answer = "5"
    session.flush()
    bank = _seeded(session)
    for text in ("CTC", "Salary?", "Location", "Experience"):
        assert bank.resolve(Question(text)) is None
    assert bank.resolve(Question("Expected CTC")).value == "5"


def test_alias_tie_goes_to_newest_and_fuzzy_tie_returns_none():
    bank = AnswerBank([E("Alpha thing", "1", ["shared alias"], id=1), E("Beta thing", "2", ["shared alias"], id=2)])
    assert bank.resolve(Question("shared alias please")).value == "2"
    bank = AnswerBank([E("Work location pune", "1", id=1), E("Work location pune", "2", id=2)])
    assert bank.resolve(Question("Work location pune")) is None


def test_short_alias_ignored_by_fuzzy():
    bank = AnswerBank([E("Something else", "1", ["ok"])])
    assert bank.resolve(Question("ok ok")) is None
    assert bank.resolve(Question("ok")) is None


def test_choice_mapping_is_conservative():
    def r(ans, opts):
        bank = AnswerBank([E("Q", ans, ["joining"], "choice")])
        res = bank.resolve(Question("joining", "choice", tuple(opts)))
        return res.value if res else None

    assert r("2 months", ["3 months", "1 month"]) is None
    assert r("30 days", ["3 days", "15 days"]) is None
    assert r("No", ["Not sure", "Yes"]) is None
    assert r("No", ["Yes", "No"]) == "No"
    assert r("Immediate", ["Immediate joiner", "Immediate joiners"]) is None  # near-tie
    assert r("30 days", ["30 days", "3 days"]) == "30 days"


def test_number_entry_on_choice_question_maps_option():
    bank = AnswerBank([E("Experience", "5", ["total experience"], "number")])
    q = Question("total experience", "choice", ("0-2", "3-5", "5"))
    assert bank.resolve(q).value == "5"
    assert bank.resolve(Question("total experience", "choice", ("0-2", "3-5"))).value == "3-5"  # the range it falls in


def test_record_answer_fuzzy_does_not_overwrite_filled(session):
    e = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Notice period"))
    e.answer = "30 days"
    e.aliases = []
    session.commit()
    q = Question("Notice Periods")
    new = record_answer(session, q, "60 days")
    assert new.id != e.id and e.answer == "30 days"


def test_blank_best_match_is_not_replaced_by_weaker_filled_entry():
    bank = AnswerBank([
        E("Expected CTC", "", ["expected ctc"], "number"),
        E("Current CTC", "10", ["ctc"], "number"),
    ])
    assert bank.resolve(Question("What is your expected CTC?")) is None


# --- C1: skill questions never share or overwrite an entry -------------------------------------

def _fixture_questions():
    import json

    from helpers import FIXTURES

    body = json.loads((FIXTURES / "naukri" / "apply" / "apply_chatbot.json").read_text())["body"]
    return [Question(item["questionName"]) for item in body["jobs"][0]["questionnaire"]]


def test_seed_has_no_generic_experience_or_work_auth_alias(session):
    exp = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Total experience (years)"))
    assert "years of experience" not in exp.aliases
    auth = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Authorised to work in India"))
    assert auth.aliases and all("india" in a for a in auth.aliases)


def test_skill_questions_each_get_their_own_entry(session):
    qs = _fixture_questions()
    assert len(qs) == 3
    entries = [record_answer(session, q, v) for q, v in zip(qs, ["3", "2", "1"])]
    session.commit()
    assert len({e.id for e in entries}) == 3
    assert [e.label for e in entries] == [q.text for q in qs]
    bank = _seeded(session)
    assert [bank.resolve(q).value for q in qs] == ["3", "2", "1"]
    assert bank.resolve(Question("How many years of experience do you have in Kubernetes?")) is None
    # the seeded total-experience entry was neither filled nor given a skill alias
    total = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Total experience (years)"))
    assert total.answer == "" and total.aliases == ["total experience", "total years of experience"]


def test_alias_hit_never_overwrites_a_filled_entry(session):
    auth = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Authorised to work in India"))
    auth.answer = "Yes"
    session.commit()
    q = Question("Are you authorised to work in India?")
    assert _seeded(session).match(q) is auth  # an alias hit on a filled entry...
    new = record_answer(session, q, "No")  # ...still never overwrites it
    session.commit()
    assert new.id != auth.id and auth.answer == "Yes"
    assert _seeded(session).resolve(q).value == "No"  # the longer, exact alias wins from now on


def test_us_work_authorisation_is_not_the_india_entry(session):
    auth = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Authorised to work in India"))
    auth.answer = "Yes"
    session.commit()
    q = Question("Are you authorized to work in the US?")
    assert _seeded(session).resolve(q) is None
    new = record_answer(session, q, "No")
    session.commit()
    assert new.id != auth.id and auth.answer == "Yes"


def test_generic_entry_never_answers_a_specific_skill():
    bank = AnswerBank([E("Experience", "7", ["experience", "total experience"], "number", id=1)])
    for text in ("Years of experience in Python", "years of experience in python?",
                 "Do you have experience in Python?", "Total years of experience in Java?"):
        assert bank.resolve(Question(text)) is None, text
    assert bank.resolve(Question("Total experience?")).value == "7"
    # fuzzy matching needs token agreement too, not just a high overall score
    bank = AnswerBank([E("Years of experience in python", "3", [], "number", id=2)])
    assert bank.resolve(Question("Years of experience in pythons")).value == "3"
    assert bank.resolve(Question("Years of experience in kubernetes")) is None
    assert bank.resolve(Question("Years of experience in python and spark")) is None


def test_compound_and_qualified_questions_go_to_the_owner(session):
    for e in session.scalars(select(AnswerEntry)):
        e.answer = "5"
    session.flush()
    bank = _seeded(session)
    for text in ("Current CTC and Expected CTC?", "Are you okay with notice period of 30 days?",
                 "What is your total experience in months?"):
        assert bank.resolve(Question(text)) is None, text
    assert bank.resolve(Question("What is your current CTC?")).value == "5"
    assert bank.resolve(Question("Are you willing to relocate?")).value == "5"


def test_number_question_needs_a_numeric_answer():
    bank = AnswerBank([E("Notice", "30 days", ["notice period"], "text", id=1)])
    assert bank.resolve(Question("Notice period?")).value == "30 days"
    assert bank.resolve(Question("Notice period?", "number")) is None
    bank = AnswerBank([E("Notice", "30", ["notice period"], "text", id=1)])
    assert bank.resolve(Question("Notice period?", "number")).value == "30"


def test_seed_alias_fix_is_one_time_and_only_for_untouched_entries(engine):
    from sqlalchemy.orm import Session

    from jobapp.models import SEED_ALIAS_FIXES

    old_exp, old_auth = SEED_ALIAS_FIXES[0][1], SEED_ALIAS_FIXES[1][1]
    with Session(engine) as s:
        exp = s.scalar(select(AnswerEntry).where(AnswerEntry.label == "Total experience (years)"))
        auth = s.scalar(select(AnswerEntry).where(AnswerEntry.label == "Authorised to work in India"))
        exp.aliases, auth.aliases, auth.answer = list(old_exp), list(old_auth), "Yes"  # a live, pre-fix DB
        s.commit()
        for _ in range(2):  # startup runs it every time; the second run changes nothing
            ensure_defaults(s)
            s.expire_all()
            assert exp.aliases == SEED_ALIAS_FIXES[0][2]
            assert auth.aliases == old_auth  # filled by the owner: left alone


# --- R15: re-answering the same question updates its entry -------------------------------------

def _count(session, **where):
    stmt = select(AnswerEntry)
    for k, v in where.items():
        stmt = stmt.where(getattr(AnswerEntry, k) == v)
    return len(session.scalars(stmt).all())


def test_same_question_updates_filled_entry_when_saved_answer_does_not_map(session):
    notice = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Notice period"))
    notice.answer = "30 days"
    session.commit()
    n = _count(session)
    q = Question("Notice period?", "choice", ("15 Days or less", "1 Month", "2 Months", "3 Months"))
    assert _seeded(session).resolve(q) is None  # "30 days" maps to no option: Needs answer
    for _ in range(3):  # owner answers; on requeue it resolves; saving again never duplicates
        entry = record_answer(session, q, "1 Month")
        session.commit()
        assert entry.id == notice.id
        assert _seeded(session).resolve(q).value == "1 Month"
    assert _count(session) == n
    assert len([e for e in session.scalars(select(AnswerEntry)) if "notice period" in e.aliases]) == 1


def test_same_question_as_number_updates_text_answer(session):
    q_text, q_num = Question("Total experience?"), Question("Total experience?", "number")
    first = record_answer(session, q_text, "5 years")
    session.commit()
    assert _seeded(session).resolve(q_num) is None  # "5 years" is not a number
    again = record_answer(session, q_num, "5")
    session.commit()
    assert again.id == first.id and _seeded(session).resolve(q_num).value == "5"
    assert _count(session, label="Total experience (years)") == 1 and _count(session, label="Total experience?") == 0


def test_exact_repeat_of_owner_question_updates_it(session):
    q = Question("Do you have a valid passport?")
    a = record_answer(session, q, "No")
    b = record_answer(session, Question("DO YOU HAVE A VALID PASSPORT"), "Yes")
    session.commit()
    assert a.id == b.id and _seeded(session).resolve(q).value == "Yes"


def test_skill_questions_stay_distinct_after_re_answering(session):
    qs = _fixture_questions()
    for values in (["3", "2", "1"], ["4", "2", "1"]):
        for q, v in zip(qs, values):
            record_answer(session, q, v)
        session.commit()
    bank = _seeded(session)
    assert [bank.resolve(q).value for q in qs] == ["4", "2", "1"]
    for q in qs:
        assert _count(session, label=q.text) == 1


WORKDAY_LABELS = ["First name", "Last name", "Phone number", "Phone device type", "Country phone code",
                  "Address line 1", "City", "State", "Postal code", "Country", "How did you hear about us"]


def test_seed_topup_adds_missing_only_and_keeps_answers(session):
    ensure_defaults(session)
    labels = {e.label for e in session.scalars(select(AnswerEntry))}
    assert set(WORKDAY_LABELS) <= labels
    # an existing install: original seeds only, one answered, one with custom aliases, one lowercase dup
    for e in list(session.scalars(select(AnswerEntry))):
        if e.label in WORKDAY_LABELS:
            session.delete(e)
    notice = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Notice period"))
    notice.answer = "30 days"
    session.add(AnswerEntry(label="city", answer="Pune", aliases=["my town"], kind="text"))
    session.commit()
    ensure_defaults(session)
    ensure_defaults(session)  # idempotent
    entries = list(session.scalars(select(AnswerEntry)))
    by_label = {}
    for e in entries:
        by_label.setdefault(e.label.lower(), []).append(e)
    assert all(len(v) == 1 for v in by_label.values())
    assert by_label["city"][0].answer == "Pune" and by_label["city"][0].aliases == ["my town"]
    assert by_label["notice period"][0].answer == "30 days"
    for label in WORKDAY_LABELS:
        assert label.lower() in by_label
    assert by_label["phone device type"][0].answer == "Mobile"
    assert by_label["first name"][0].answer == ""


def test_workday_seed_aliases_match_their_own_labels(session):
    ensure_defaults(session)
    bank = AnswerBank(list(session.scalars(select(AnswerEntry))))
    for q, label in [
        ("First Name", "First name"), ("Given Name(s)", "First name"), ("Family Name", "Last name"),
        ("Phone Number", "Phone number"), ("Phone Device Type", "Phone device type"),
        ("Country Phone Code", "Country phone code"), ("Address Line 1", "Address line 1"),
        ("City", "City"), ("State / Province", "State"), ("Postal Code", "Postal code"), ("Country", "Country"),
        ("How Did You Hear About Us?", "How did you hear about us"),
        ("Current location", "Current location"), ("Where are you located?", "Current location"),
    ]:
        hit = bank.match(Question(q), include_blank=True)
        assert hit is not None and hit.label == label, (q, hit and hit.label)


def test_unit_words_do_not_block_alias_match():
    bank = AnswerBank([
        E("Current CTC", "10", ["current ctc", "current salary", "present ctc", "current annual ctc"], "number", id=1),
        E("Expected CTC", "20", ["expected ctc", "expected salary"], "number", id=2),
        E("Total experience", "5", ["total experience", "experience"], "number", id=3),
    ])
    for text, want in [
        ("What is your current CTC in Lacs per annum?", "10"),
        ("Current CTC (LPA)", "10"),
        ("Current CTC in INR", "10"),
        ("Expected CTC (in LPA)", "20"),
        ("Expected CTC in lakhs", "20"),
        ("What is your expected salary per annum?", "20"),
    ]:
        r = bank.resolve(Question(text, "number"))
        assert r is not None and r.value == want, text
    assert bank.resolve(Question("How many years of experience do you have in Python?", "number")) is None


R16_LABELS = ["Degree", "Field of study", "LinkedIn URL"]


def test_r16_education_and_linkedin_seeds_topped_up_keeping_answers(session):
    ensure_defaults(session)
    seeded = {e.label: e for e in session.scalars(select(AnswerEntry))}
    assert seeded["Degree"].kind == "choice" and seeded["Field of study"].kind == "choice"
    assert seeded["LinkedIn URL"].kind == "text"
    assert all(seeded[label].answer == "" for label in R16_LABELS)
    # an install from before R16: the three seeds missing, other answers saved
    for label in R16_LABELS:
        session.delete(seeded[label])
    seeded["First name"].answer = "Jane"
    seeded["Notice period"].answer = "30 days"
    session.commit()
    ensure_defaults(session)
    ensure_defaults(session)  # idempotent
    by_label = {}
    for e in session.scalars(select(AnswerEntry)):
        by_label.setdefault(e.label, []).append(e)
    assert all(len(by_label[label]) == 1 for label in R16_LABELS)
    assert by_label["First name"][0].answer == "Jane" and by_label["Notice period"][0].answer == "30 days"


def test_r16_seed_aliases_match_workday_wording_and_do_not_collide(session):
    ensure_defaults(session)
    bank = AnswerBank(list(session.scalars(select(AnswerEntry))))
    for q, label in [
        ("Degree", "Degree"), ("Highest degree", "Degree"),
        ("Field of Study", "Field of study"), ("Major", "Field of study"), ("Specialization", "Field of study"),
        ("LinkedIn", "LinkedIn URL"), ("LinkedIn profile URL", "LinkedIn URL"),
        ("Social network URL", "LinkedIn URL"),
        # existing seeds still answer their own questions
        ("Country Phone Code", "Country phone code"), ("City", "City"), ("Notice period", "Notice period"),
    ]:
        hit = bank.match(Question(q), include_blank=True)
        assert hit is not None and hit.label == label, (q, hit and hit.label)
    for q in ("Do you have a Master's degree?", "What was your major project?"):
        assert bank.match(Question(q), include_blank=True) is None, q
    new = [a for e in session.scalars(select(AnswerEntry)) if e.label in R16_LABELS for a in e.aliases]
    old = [a for e in session.scalars(select(AnswerEntry)) if e.label not in R16_LABELS for a in e.aliases]
    assert not set(new) & set(old)


def test_all_filler_question_matches_only_an_exact_label_or_alias():
    # "State" is all filler words: only an entry whose label or alias is exactly "state" answers it.
    bank = AnswerBank([E("State", "Karnataka", ["state", "state province"], "choice", id=1),
                       E("Statement of purpose", "x", ["statement"], id=2)])
    assert bank.match(Question("State")).id == 1
    assert bank.match(Question("State?")).id == 1
    assert bank.match(Question("Please state")) is None
    assert AnswerBank([E("Other", "x", ["other"])]).match(Question("State")) is None


def test_resolve_exact_only_needs_the_whole_question_as_label_or_alias():
    bank = AnswerBank([E("Privacy notice", "Yes", ["accept the privacy notice"], "choice", id=1),
                       E("Do you accept the privacy notice", "No", [], "choice", id=2)])
    q = Question("Do you accept the privacy notice?", "choice", ("Yes", "No"))
    assert bank.resolve(q, exact_only=True) == Resolved(2, "No")
    assert AnswerBank([E("Privacy notice", "Yes", ["accept the privacy notice"], "choice")]).resolve(
        q, exact_only=True) is None


def test_previously_worked_seed_answers_no(session):
    """Owner decision A (round 3): the seed answers "No" from the start, and top-up adds it to old installs."""
    e = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Previously worked for this company"))
    assert e.answer == "No" and e.kind == "choice"
    session.delete(e)
    session.commit()
    ensure_defaults(session)
    e = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Previously worked for this company"))
    assert e.answer == "No"


def test_legacy_bare_from_to_get_a_work_experience_alias(session):
    """Round 7: questions in repeating sections are "<Section> — <Label>". A bare "From"/"To" saved before
    (only ever asked by Work Experience) keeps answering Work Experience, never Education."""
    from jobapp.answers import AnswerBank, Question

    session.add_all([AnswerEntry(label="From", answer="2023-07-07", aliases=["from"]),
                     AnswerEntry(label="To", answer="", aliases=["to"])])
    session.commit()
    ensure_defaults(session)
    ensure_defaults(session)  # idempotent
    frm = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "From"))
    to = session.scalar(select(AnswerEntry).where(AnswerEntry.label == "To"))
    assert frm.aliases == ["from", "Work Experience — From"] and to.aliases == ["to", "Work Experience — To"]
    bank = AnswerBank(list(session.scalars(select(AnswerEntry))))
    assert bank.match(Question("Work Experience — From")) is frm
    assert bank.match(Question("Education — From")) is None


def test_date_question_answers_keep_their_granularity(session):
    from jobapp.answers import Question

    e = record_answer(session, Question("Work Experience — From", "date", ("month",)), "2023-07")
    assert (e.kind, e.answer) == ("month", "2023-07")
    old = AnswerEntry(label="Work Experience — To", answer="July 2024", aliases=[], kind="text")
    session.add(old)
    session.flush()
    e = record_answer(session, Question("Work Experience — To", "date", ("month",)), "2024-07")
    assert e is old and (e.kind, e.answer) == ("month", "2024-07")


def test_a_list_answer_is_used_as_written_for_a_type_in_question():
    # Live Naukri 2026-12-15 (Novotree): "current CTC in Lacs" was saved from a list question, then
    # asked as a type-in one. It was re-asked three times; a list answer has nothing to match without options.
    from jobapp.answers import AnswerBank, Question
    from jobapp.models import AnswerEntry
    e = AnswerEntry(id=9, label="What is your current CTC in Lacs per annum?", answer="18",
                    aliases=["what is your current ctc in lacs per annum"], kind="choice", sensitive=False)
    bank = AnswerBank([e])
    got = bank.resolve(Question("What is your current CTC in Lacs per annum?", "text"))
    assert got is not None and (got.entry_id, got.value) == (9, "18")
    assert bank.resolve(Question("What is your current CTC in Lacs per annum?", "number")).value == "18"
    # with options it must still be one of them
    assert bank.resolve(Question("What is your current CTC in Lacs per annum?", "choice", ("10-15", "15-20"))).value == "15-20"


# --- Synonyms: one entry answers the same question however a site words it (bank of 204, 2026-12-16) ---

def test_synonyms_match_the_same_skill_however_it_is_written():
    bank = AnswerBank([E("How many years of experience do you have in Generative Ai?", "3",
                         ["how many years of experience do you have in generative ai"], id=40)])
    for asked in ("How many years of experience do you have in GEN AI?",
                  "How many years of experience do you have in GenAI?"):
        assert bank.resolve(Question(asked)).entry_id == 40, asked
    llm = AnswerBank([E("How many years of experience do you have in LLM?", "3",
                        ["how many years of experience do you have in llm"], id=41)])
    assert llm.resolve(Question("How many years of experience do you have in Large Language Model?")).entry_id == 41
    nlp = AnswerBank([E("How many years of experience do you have in NLP?", "3",
                        ["how many years of experience do you have in nlp"], id=42)])
    assert nlp.resolve(Question("How many years of experience do you have in Natural Language Processing?")).entry_id == 42


def test_abbreviated_ctc_is_the_same_as_current_ctc():
    bank = AnswerBank([E("Current CTC", "23", ["current ctc"], "number", id=2),
                       E("Expected CTC", "28", ["expected ctc"], "number", id=3)])
    assert bank.resolve(Question("CCTC")).entry_id == 2
    assert bank.resolve(Question("ECTC")).entry_id == 3


def test_synonyms_never_join_different_skills_or_countries():
    bank = AnswerBank([E("How many years of experience do you have in Python?", "3",
                         ["how many years of experience do you have in python"], id=1),
                       E("Are you legally authorized to work in India?", "Yes",
                         ["are you legally authorized to work in india"], id=2)])
    assert bank.resolve(Question("How many years of experience do you have in Salesforce?")) is None
    assert bank.resolve(Question("How many years of experience do you have in AI?")) is None
    assert bank.resolve(Question("Are you legally authorized to work in the United States?")) is None


# --- One number answers a range question too ---

def test_a_number_picks_the_one_range_option_it_falls_in():
    bank = AnswerBank([E("Notice period (days)", "30", ["notice period days"], "number", id=1),
                       E("Years in Python", "3", ["years in python"], "number", id=2)])
    notice = Question("Notice period (days)", "choice", ("0 to 30 days", "31 to 60 days", "61 to 90 days"))
    assert bank.resolve(notice).value == "0 to 30 days"
    years = Question("Years in Python", "choice", ("0-2", "2-4 years", "5+ years"))
    assert bank.resolve(years).value == "2-4 years"
    more = Question("Years in Python", "choice", ("Less than 1 year", "1-2 years", "More than 2 years"))
    assert bank.resolve(more).value == "More than 2 years"


def test_a_number_on_a_shared_edge_or_outside_every_range_is_asked():
    bank = AnswerBank([E("Years in Python", "2", ["years in python"], "number", id=2)])
    assert bank.resolve(Question("Years in Python", "choice", ("0-2", "2-4", "5+"))) is None  # both 0-2 and 2-4
    lakhs = AnswerBank([E("Current CTC", "23", ["current ctc"], "number", id=1)])
    rupees = Question("Current CTC", "choice", ("20,00,000 to 25,00,000 INR", "25,00,000 to 30,00,000 INR"))
    assert lakhs.resolve(rupees) is None  # 23 is lakhs, the options are rupees: never guessed
