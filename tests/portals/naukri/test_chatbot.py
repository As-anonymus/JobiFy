import json

import pytest

from jobapp.answers import AnswerBank, Question
from jobapp.models import AnswerEntry
from jobapp.portals.naukri.chatbot import (
    ApplyTraffic,
    ChatbotError,
    UnsupportedInput,
    confirmation_names_job,
    question_from_turn,
    run_chatbot,
)
from helpers import FIXTURES

APPLY_DIR = FIXTURES / "naukri" / "apply"


def body(name: str) -> dict:
    return json.loads((APPLY_DIR / name).read_text())["body"]


def entry(id, label, answer, aliases, kind="text"):
    return AnswerEntry(id=id, label=label, answer=answer, aliases=aliases, kind=kind)


PY = Question("How many years of experience do you have in Python?")
SQL = Question("How many years of experience do you have in SQL?")
AWS = Question("How many years of experience do you have in AWS ?")


class FakeChatbot:
    """Scripted chatbot: asks `questions` in order, then reports `final`."""

    def __init__(self, questions, final="applied", pending=None, fail_answer=None):
        self.questions = list(questions)
        self.final = final
        self.pending = pending  # what unanswered_questions() returns; None = derive from script
        self.fail_answer = fail_answer
        self.answers: list[tuple[Question, object]] = []
        self.i = 0

    async def current_question(self):
        return self.questions[self.i] if self.i < len(self.questions) else None

    async def answer(self, q, value):
        if self.fail_answer is not None:
            raise self.fail_answer
        self.answers.append((q, value))
        self.i += 1

    async def outcome(self):
        return self.final if self.i >= len(self.questions) else "pending"

    async def unanswered_questions(self):
        if self.pending is not None:
            return tuple(self.pending)
        return tuple(self.questions[self.i:])


def counting_delay():
    calls = []

    async def delay():
        calls.append(1)

    return delay, calls


def bank(*entries):
    return AnswerBank(list(entries))


# Keyed by the whole question, the way record_answer saves the owner's answers.
PY_E = entry(1, "Python experience", "5", ["how many years of experience do you have in python"], "number")
SQL_E = entry(2, "SQL experience", "4", ["how many years of experience do you have in sql"], "number")
AWS_E = entry(3, "AWS experience", "2", ["how many years of experience do you have in aws"], "number")


async def test_unknown_question_stops_before_answering():
    cb = FakeChatbot([PY, SQL, AWS])
    delay, delays = counting_delay()
    r = await run_chatbot(cb, bank(PY_E), delay)
    assert r.outcome == "needs_answer"
    # Python was answered; SQL is unknown, so nothing was typed for it.
    assert [q for q, _ in cb.answers] == [PY]
    assert len(delays) == 1
    # Every still-unanswered question the bank cannot answer comes back in one go.
    assert r.questions == (SQL, AWS)


async def test_unknown_question_skips_pending_questions_the_bank_knows():
    cb = FakeChatbot([SQL, PY, AWS])
    r = await run_chatbot(cb, bank(PY_E), counting_delay()[0])
    assert r.outcome == "needs_answer" and cb.answers == []
    assert r.questions == (SQL, AWS)


async def test_unknown_question_without_questionnaire_returns_current_only():
    cb = FakeChatbot([PY, SQL, AWS], pending=())
    r = await run_chatbot(cb, bank(), counting_delay()[0])
    assert r.outcome == "needs_answer" and r.questions == (PY,) and cb.answers == []


async def test_known_questions_answered_then_applied():
    cb = FakeChatbot([PY, SQL, AWS])
    delay, delays = counting_delay()
    r = await run_chatbot(cb, bank(PY_E, SQL_E, AWS_E), delay)
    assert r.outcome == "applied"
    assert [(q.text, v) for q, v in cb.answers] == [(PY.text, "5"), (SQL.text, "4"), (AWS.text, "2")]
    assert len(delays) == 3


async def test_choice_and_multi_values_passed_through():
    notice = Question("What is your notice period?", "choice", ("Immediate", "15 days", "1 month"))
    langs = Question("Which languages do you know?", "multi", ("Python", "Java", "SQL"))
    cb = FakeChatbot([notice, langs])
    b = bank(entry(1, "Notice period", "15 days", ["notice period"], "choice"),
             entry(2, "Languages known", "Python, SQL", ["languages"], "choice"))
    r = await run_chatbot(cb, b, counting_delay()[0])
    assert r.outcome == "applied"
    assert cb.answers == [(notice, "15 days"), (langs, ("Python", "SQL"))]


async def test_too_many_questions_fails():
    qs = [Question(f"Years of experience in python round {i}?") for i in range(4)]
    cb = FakeChatbot(qs)
    b = bank(*(entry(i, q.text, "5", [q.text], "number") for i, q in enumerate(qs, 1)))
    r = await run_chatbot(cb, b, counting_delay()[0], max_questions=3)
    assert r.outcome == "failed" and r.reason == "Too many questions"
    assert len(cb.answers) == 3


async def test_used_entry_ids_reported():
    cb = FakeChatbot([PY, AWS])
    r = await run_chatbot(cb, bank(PY_E, SQL_E, AWS_E), counting_delay()[0])
    assert r.outcome == "applied" and r.used_entry_ids == (1, 3)


async def test_reasked_question_fails_without_resending():
    cb = FakeChatbot([PY, PY, SQL])
    r = await run_chatbot(cb, bank(PY_E, SQL_E), counting_delay()[0])
    assert r.outcome == "failed" and r.reason == f"Chatbot re-asked '{PY.text}' (answer rejected?)"
    assert len(cb.answers) == 1


async def test_needs_answer_prefers_questionnaire_wording_without_duplicates():
    loose = Question("How many years experience do you have in SQL?")  # bot wording differs slightly
    cb = FakeChatbot([loose], pending=(PY, SQL, AWS))
    r = await run_chatbot(cb, bank(PY_E), counting_delay()[0])
    # SQL once, in the questionnaire's wording; AWS (about 93 similar to SQL) is still listed.
    assert r.outcome == "needs_answer" and r.questions == (SQL, AWS)


async def test_unsupported_input_fails_with_reason():
    cb = FakeChatbot([PY], fail_answer=UnsupportedInput(PY.text))
    r = await run_chatbot(cb, bank(PY_E), counting_delay()[0])
    assert r.outcome == "failed"
    assert r.reason == f"Could not answer '{PY.text}' (unsupported input)"


async def test_unsupported_kind_fails_without_answering():
    upload = Question("Upload your portfolio", "file")
    cb = FakeChatbot([upload])
    r = await run_chatbot(cb, bank(entry(1, "Portfolio", "x", ["portfolio"])), counting_delay()[0])
    assert r.outcome == "failed" and "unsupported input" in r.reason and cb.answers == []


async def test_chatbot_error_becomes_failed():
    cb = FakeChatbot([PY], fail_answer=ChatbotError("No reply from the chatbot"))
    r = await run_chatbot(cb, bank(PY_E), counting_delay()[0])
    assert r.outcome == "failed" and r.reason == "No reply from the chatbot"


async def test_no_question_and_no_success_fails():
    cb = FakeChatbot([], final="pending")
    r = await run_chatbot(cb, bank(), counting_delay()[0])
    assert r.outcome == "failed" and "without" in r.reason


# --- JSON parsing (observed fixtures) ---

def test_question_from_first_turn_skips_greeting():
    q = question_from_turn(body("apply_chatbot.json")["chatbotResponse"])
    assert q == PY


def test_question_from_respond_turns():
    assert question_from_turn(body("respond_q2.json")) == SQL
    assert question_from_turn(body("respond_q3.json")) == AWS


def test_final_turn_has_no_question():
    assert question_from_turn(body("respond_done.json")) is None


def test_question_from_turn_with_options():
    # SYNTHETIC: option-bearing turns were never observed (docs/naukri-apply-notes.md, "Not observed").
    turn = {"speechResponse": [{"response": "Are you willing to relocate?", "type": "text"}],
            "input": {"type": "radio"},
            "options": [{"id": "1", "label": "Yes"}, {"id": "2", "label": "No"}]}
    assert question_from_turn(turn) == Question("Are you willing to relocate?", "choice", ("Yes", "No"))
    turn = {**turn, "input": {"type": "checkbox"}}
    assert question_from_turn(turn).kind == "multi"


def test_question_with_only_a_skip_chip_is_typed():
    # Seen live (Coforge): an optional text question offers a "Skip" chip next to the typing box.
    turn = {"speechResponse": [{"response": "How many years of experience do you have in RAG?", "type": "text"}],
            "input": {"type": "text"}, "options": [{"id": "s", "label": "Skip"}]}
    assert question_from_turn(turn) == Question("How many years of experience do you have in RAG?", "text", ())
    turn = {**turn, "input": {"type": "radio"}, "options": [{"label": "Yes"}, {"label": "No"}, {"label": "Skip"}]}
    assert question_from_turn(turn) == Question("How many years of experience do you have in RAG?", "choice", ("Yes", "No"))


def test_traffic_instant_and_committed():
    t = ApplyTraffic("041226011455")
    t.record("apply", 200, body("apply_instant.json"))
    assert t.instant_applied() and not t.committed()
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    assert not t.instant_applied() and t.latest_turn()["currentNodeName"] == "apply0"
    t.record("respond", 200, body("respond_q2.json"))
    assert t.latest_turn()["currentNodeName"] == "apply1" and not t.committed()
    t.record("respond", 200, body("respond_done.json"))
    assert t.committed()


def test_traffic_ignores_another_jobs_apply_response():
    t = ApplyTraffic("999999999999")
    t.record("apply", 200, body("apply_instant.json"))
    assert not t.names_this_job() and not t.instant_applied() and t.apply_failure() is None
    assert t.unanswered_questions() == ()


def test_traffic_commit_needs_data_committed_and_this_job():
    done = body("respond_done.json")
    t = ApplyTraffic("021226023317")
    t.record("respond", 200, {**done, "dataCommitted": False})  # isApply true, not committed
    assert not t.committed()
    t.record("respond", 200, {**done, "applyData": {"999999999999": {"answers": {}}}})
    assert not t.committed()
    t.record("respond", 200, done)
    assert t.committed()


def test_traffic_questionnaire_type():
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    assert t.questionnaire_type("How many years of experience do you have in SQL?") == "Text Box"
    assert t.questionnaire_type("Unlisted question?") is None


def test_traffic_questionnaire_type_tolerates_slight_rewording():
    b = body("apply_chatbot.json")
    b["jobs"][0]["questionnaire"][1]["questionType"] = "Radio Button"  # SYNTHETIC: SQL entry
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, b)
    assert t.questionnaire_type("How many years experience do you have in SQL ?") == "Radio Button"
    assert t.questionnaire_type("How many years of experience do you have in AWS?") == "Text Box"


SAVE = "https://www.naukri.com/myapply/saveApply"


@pytest.mark.parametrize(("url", "expected"), [
    (f"{SAVE}?strJobsarr=[021226023317]&applytype=single", True),
    (f"{SAVE}?strJobsarr=%5B021226023317%5D", True),
    (f'{SAVE}?strJobsarr=["021226023317","041226011455"]', True),
    (f"{SAVE}?strJobsarr=[041226011455]", False),
    (f"{SAVE}?strJobsarr=[1021226023317]", False),
    (f"{SAVE}?strJobsarr=[02122602331]", False),
    (f"{SAVE}?multiApplyResp=%7B%22021226023317%22%3A200%7D", False),
    ("https://www.naukri.com/job-listings-x-021226023317?strJobsarr=[021226023317]", False),
])
def test_confirmation_names_job(url, expected):
    assert confirmation_names_job(url, "021226023317") is expected


def test_traffic_unanswered_questions():
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    assert t.unanswered_questions() == (PY, SQL, AWS)
    t.record("respond", 200, body("respond_q2.json"))
    assert t.unanswered_questions() == (SQL, AWS)
    t.record("respond", 200, body("respond_q3.json"))
    assert t.unanswered_questions() == (AWS,)


def test_unanswered_questions_leave_out_optional_and_profile_filled_entries():
    t = ApplyTraffic("021226023317")
    data = body("apply_chatbot.json")
    q = data["jobs"][0]["questionnaire"] if isinstance(data.get("jobs"), list) else data["jobs"]["questionnaire"]
    q[1]["isMandatory"] = False                 # SQL: optional
    q[2]["profileFieldName"] = "currentCtc"     # AWS: filled from the profile
    t.record("apply", 200, data)
    assert t.unanswered_questions() == (PY,)


def test_questionnaire_options_fall_back_to_dddata_and_metadata():
    from jobapp.portals.naukri.chatbot import question_from_item

    base = {"questionName": "Notice period?", "questionType": "List Menu", "answerOption": {}}
    q = question_from_item({**base, "ddData": [{"label": "15 days"}, {"label": "30 days"}]})
    assert q.kind == "choice" and q.options == ("15 days", "30 days")
    q = question_from_item({**base, "ddData": None, "answerOptionsMetadata": {"options": ["Yes", "No"]}})
    assert q.options == ("Yes", "No")
    # metadata that is not a list of options never turns a text question into a choice
    q = question_from_item({"questionName": "Why us?", "questionType": "Text Box", "answerOption": {},
                            "ddData": None, "answerOptionsMetadata": {"maxLength": 100}})
    assert q.kind == "text" and q.options == ()


async def test_unsupported_pending_question_fails_instead_of_asking_the_owner():
    when = Question("When can you start?", "date")
    cb = FakeChatbot([SQL], pending=(SQL, when))
    r = await run_chatbot(cb, bank(), counting_delay()[0])
    assert r.outcome == "failed" and r.reason == "Could not answer 'When can you start?' (unsupported input)"


async def test_saved_answer_for_optionless_pending_choice_is_not_asked_again():
    # Live 2026-12-05: Naukri's questionnaire listed "current CTC" as a choice without options. The
    # bank cannot map a saved answer to options it does not have, so the owner was asked for CTC on
    # every chatbot job even though it was saved. A saved answer means "known" for a question the bot
    # has not asked yet; when the bot does ask, it sends the options and the answer is mapped then.
    ctc = Question("What is your current CTC in Lacs per annum?", "choice", ())
    ctc_e = entry(9, ctc.text, "23", [ctc.text.lower().rstrip("?")], "choice")
    cb = FakeChatbot([SQL], pending=[SQL, ctc])
    r = await run_chatbot(cb, bank(ctc_e), counting_delay()[0])
    assert r.outcome == "needs_answer" and r.questions == (SQL,)


async def test_blank_entry_for_optionless_pending_choice_is_still_asked():
    ctc = Question("What is your current CTC in Lacs per annum?", "choice", ())
    cb = FakeChatbot([SQL], pending=[SQL, ctc])
    r = await run_chatbot(cb, bank(), counting_delay()[0])
    assert r.questions == (SQL, ctc)


# --- a rejected apply is never "applied" (seen live: applyStatus 406 + validationError) ---

def rejected_body(job_id="021226023317", status=406, message="The field is mandatory."):
    return {"applyStatus": {job_id: status},
            "jobs": [{"jobId": job_id, "validationError": [{"field": "q1", "customErrorCode": 288, "message": message}]}]}


def test_apply_failure_reports_rejection():
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, rejected_body())
    assert t.rejection() == "Naukri rejected the application (406): The field is mandatory."
    assert t.apply_failure() == t.rejection()
    assert not t.instant_applied()


def test_apply_failure_on_status_alone_or_validation_error_alone():
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, {"applyStatus": {"021226023317": 500}, "jobs": [{"jobId": "021226023317"}]})
    assert t.apply_failure() == "Naukri rejected the application (500)"
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, {"jobs": [{"jobId": "021226023317", "validationError": [{"message": "Bad."}]}]})
    assert t.apply_failure() == "Naukri rejected the application: Bad."


def test_instant_apply_200_is_not_a_rejection():
    t = ApplyTraffic("041226011455")
    t.record("apply", 200, body("apply_instant.json"))
    assert t.rejection() is None and t.apply_failure() is None and t.instant_applied()
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    assert t.rejection() is None and t.apply_failure() is None


def test_latest_apply_response_decides():
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    t.record("respond", 200, body("respond_done.json"))
    assert t.committed() and t.rejection() is None
    t.record("apply", 200, rejected_body())  # the final apply POST bounced
    assert t.committed() and t.rejection() is not None


class _Page:
    """Confirmation page showing and a committed chatbot: the page alone would say applied."""

    url = "https://www.naukri.com/myapply/saveApply?strJobsarr=[021226023317]"

    def locator(self, selector):
        return self

    def filter(self, **kw):
        return self

    async def count(self):
        return 1


async def test_outcome_error_when_latest_apply_was_rejected_even_if_committed_and_confirmed():
    from jobapp.portals.naukri.chatbot import PlaywrightChatbotPage

    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    t.record("respond", 200, body("respond_done.json"))
    cb = PlaywrightChatbotPage(_Page(), t, confirm_timeout_ms=300)
    assert await cb.outcome() == "applied"  # control: no rejection yet
    t.record("apply", 200, rejected_body())
    assert await cb.outcome() == "error"


async def test_run_chatbot_fails_with_the_rejection_reason():
    from jobapp.portals.naukri.chatbot import PlaywrightChatbotPage

    t = ApplyTraffic("021226023317")
    t.record("apply", 200, rejected_body())
    t.record("respond", 200, body("respond_done.json"))
    cb = PlaywrightChatbotPage(_Page(), t, confirm_timeout_ms=300)

    async def no_delay():
        return None

    r = await run_chatbot(cb, AnswerBank([]), no_delay)
    assert r.outcome == "failed" and r.reason == "Naukri rejected the application (406): The field is mandatory."


# --- a lost or odd final apply response never ends "applied" on committed() alone ---

class _UnconfirmedPage(_Page):
    url = "https://www.naukri.com/mnjuser/inbox"

    async def count(self):
        return 0


def _committed_traffic():
    t = ApplyTraffic("021226023317")
    t.record("apply", 200, body("apply_chatbot.json"))
    t.record("respond", 200, body("respond_done.json"))
    return t


async def test_committed_with_readable_final_apply_is_applied():
    from jobapp.portals.naukri.chatbot import PlaywrightChatbotPage

    t = _committed_traffic()
    t.record("apply", 200, {"applyStatus": {"021226023317": 200}, "jobs": [{"jobId": "021226023317", "status": 200}]})
    assert await PlaywrightChatbotPage(_UnconfirmedPage(), t, confirm_timeout_ms=300).outcome() == "applied"
    assert await PlaywrightChatbotPage(_UnconfirmedPage(), _committed_traffic(), confirm_timeout_ms=300).outcome() == "applied"


async def test_body_lost_after_commit_is_not_applied_without_confirmation():
    from jobapp.portals.naukri.chatbot import UNREADABLE_FINAL, PlaywrightChatbotPage

    t = _committed_traffic()
    t.record("apply", 200, None)  # the final apply POST's body could not be read
    assert t.committed() and t.final_unreadable()
    cb = PlaywrightChatbotPage(_UnconfirmedPage(), t, confirm_timeout_ms=300)
    assert await cb.outcome() == "error" and cb.failure_reason() == UNREADABLE_FINAL
    r = await run_chatbot(cb, AnswerBank([]), _no_delay)
    assert r.outcome == "failed" and r.reason == UNREADABLE_FINAL
    # the confirmation page naming the job is still proof
    assert await PlaywrightChatbotPage(_Page(), t, confirm_timeout_ms=300).outcome() == "applied"


async def test_http_406_with_odd_body_is_a_rejection():
    from jobapp.portals.naukri.chatbot import PlaywrightChatbotPage

    for odd in (None, ["x"], {"unexpected": True}):
        t = _committed_traffic()
        t.record("apply", 406, odd)
        assert t.rejection() == "Naukri rejected the application (406)"
        assert await PlaywrightChatbotPage(_Page(), t, confirm_timeout_ms=300).outcome() == "error"


async def _no_delay():
    return None


async def test_outcome_not_applied_when_final_post_is_unreadable_mid_loop():
    import asyncio
    from jobapp.portals.naukri.chatbot import PlaywrightChatbotPage

    class Page(PlaywrightChatbotPage):
        async def confirmed(self):
            return False

    t = ApplyTraffic("123")
    t.record("apply", 200, {"chatbotResponse": {"x": 1}, "jobs": [{"jobId": "123"}]})
    t.record("respond", 200, {"dataCommitted": True, "isApply": True, "applyData": {"123": {}}})
    cb = Page(page=None, traffic=t, confirm_timeout_ms=1000)

    async def lost_final():
        await asyncio.sleep(0.3)
        t.record("apply", 200, None)

    task = asyncio.create_task(lost_final())
    out = await cb.outcome()
    await task
    assert out == "error" and t.final_unreadable()


def test_401_403_apply_is_a_login_problem_not_a_rejection():
    for status in (401, 403):
        t = ApplyTraffic("123")
        t.record("apply", status, {"message": "denied"})
        assert t.rejection() is None and t.auth_failed()
    t = ApplyTraffic("123")
    t.record("apply", 500, None)
    assert t.rejection() and not t.auth_failed()
