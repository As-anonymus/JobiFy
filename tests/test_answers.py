import itertools

from sqlalchemy import select

from jobapp.answers import AnswerBank, Question, record_answer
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
    q = Question("Expected CTC (in lakhs)?", "number")
    entry = record_answer(session, q, "30")
    assert entry.label == "Expected CTC" and entry.answer == "30"
    # the question already contains the alias "expected ctc", so no new alias is added
    assert "Expected CTC (in lakhs)?" not in entry.aliases
    entry2 = record_answer(session, Question("Expected remuneration"), "x")
    assert entry2.label == "Expected remuneration"
    assert session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Current CTC")).answer == ""


def test_record_answer_creates_new_entry(session):
    n = len(session.scalars(select(AnswerEntry)).all())
    entry = record_answer(session, Question("Favourite colour?", "choice", ("Red", "Blue")), "Blue")
    assert entry.kind == "choice" and entry.aliases == ["Favourite colour?"] and entry.label == "Favourite colour?"
    assert len(session.scalars(select(AnswerEntry)).all()) == n + 1
    assert record_answer(session, Question("Shoe size", "number"), "9").kind == "number"


def test_seed_once(session):
    count = len(session.scalars(select(AnswerEntry)).all())
    assert count == 7
    ensure_defaults(session)
    assert len(session.scalars(select(AnswerEntry)).all()) == 7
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


def test_ties_return_none():
    bank = AnswerBank([E("Alpha thing", "1", ["shared alias"], id=1), E("Beta thing", "2", ["shared alias"], id=2)])
    assert bank.resolve(Question("shared alias please")) is None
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
    assert bank.resolve(Question("total experience", "choice", ("0-2", "3-5"))) is None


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
