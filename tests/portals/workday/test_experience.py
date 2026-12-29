"""My Experience put right from the owner's saved work and education (fill_step against a recording driver)."""
from jobapp.answers import AnswerBank
from jobapp.history import Education, History, Work
from jobapp.portals.workday import experience
from jobapp.models import AnswerEntry
from jobapp.portals.workday.form import FieldView, FillError, StepView, fill_step
from helpers import no_sleep

DEGREES = ("High School", "Associates", "Bachelors", "Masters", "Doctorate", "MBA")


def E(label, answer, kind="text"):
    return AnswerEntry(id=1, label=label, answer=answer, aliases=[], kind=kind)


def F(aid, label, kind="text", options=(), required=False, value="", rejected=False):
    return FieldView(aid, label, kind, tuple(options), required, value, rejected=rejected)

ACME = Work("Senior Engineer", "Acme Labs", "Pune", "2021-07", "", True, "Built the ranking service.")
GLOBEX = Work("Data Analyst", "Globex Ltd", "", "2018-03", "2021-06", False, "")
TECH = Education("Example Institute of Technology", "B.Tech", "Computer Science", "2014", "2018")
SCHOOL = Education("Hill High School", "High School", "", "2012", "2014")


class Driver:
    def __init__(self, results=None):
        self.calls, self.results = [], results or {}

    def fills(self):
        return self.calls

    async def type_text(self, f, value): self.calls.append(("type", f.automation_id, value))
    async def clear_text(self, f): self.calls.append(("clear", f.automation_id))
    async def choose_option(self, f, label): self.calls.append(("choose", f.automation_id, label))
    async def prompt_options(self, f, search): return tuple(self.results.get(f.automation_id, ()))
    async def choose_prompt(self, f, search, label): self.calls.append(("pick", f.automation_id, label))
    async def remove_pill(self, f, label): self.calls.append(("unpick", f.automation_id, label))
    async def check(self, f): self.calls.append(("check", f.automation_id))
    async def uncheck(self, f): self.calls.append(("uncheck", f.automation_id))
    async def set_date(self, f, day, month, year): self.calls.append(("date", f.automation_id, day, month, year))
    async def attach_file(self, f, path): self.calls.append(("attach", f.automation_id, path))


def work(n, title="", company="", start="", end="", **kw):
    p = f"workExperience-{n}--"
    out = [F(p + "jobTitle", "Job Title", required=True, value=title), F(p + "companyName", "Company", required=True, value=company),
           F(p + "startDate", "From", "date", ("month",), True, start)]
    if kw.get("box") is not None:
        out.append(F(p + "currentlyWorkHere", "I currently work here", "checkbox", value="true" if kw["box"] else ""))
    if not kw.get("box"):
        out.append(F(p + "endDate", "To", "date", ("month",), True, end))
    if "text" in kw:
        out.append(F(p + "roleDescription", "Role Description", value=kw["text"]))
    return out


def school(n, name="", degree="", field="", **kw):
    p = f"education-{n}--"
    return [F(p + "schoolName", "School or University", required=True, value=name),
            F(p + "degree", "Degree", "choice", kw.get("degrees", DEGREES), True, degree),
            F(p + "fieldOfStudy", "Field of Study", "choice", value=field)]


async def run(fields, history, entries=(), prompts=None):
    d = Driver(prompts)
    out = await fill_step(d, StepView("My Experience", tuple(fields), False), AnswerBank(list(entries), history), no_sleep)
    return out, d.fills()


async def test_wrong_and_missing_values_of_two_jobs_are_each_put_right():
    fields = work(4, "Acme Labs", "Senior Engineer", "1/2021", box=False) + work(9, "Data Analyst", "Globex", "", "6/2021", box=False)
    out, did = await run(fields, History((ACME, GLOBEX)))
    assert out.unknown == () and out.unsupported is None and out.reread
    assert did == [("type", "workExperience-4--jobTitle", "Senior Engineer"), ("type", "workExperience-4--companyName", "Acme Labs"),
                   ("date", "workExperience-4--startDate", 1, 7, 2021), ("check", "workExperience-4--currentlyWorkHere"),
                   ("type", "workExperience-9--companyName", "Globex Ltd"), ("date", "workExperience-9--startDate", 1, 3, 2018)]


async def test_right_values_are_left_alone_whatever_their_case():
    fields = work(4, "SENIOR ENGINEER", "Acme Labs", "7/2021", box=True, text="• Built the  ranking service")
    out, did = await run(fields, History((ACME,)))
    assert did == [] and out.unknown == () and not out.reread


async def test_a_past_job_marked_as_current_is_unticked():
    out, did = await run(work(4, "Data Analyst", "Globex Ltd", "3/2018", box=True), History((GLOBEX,)))
    assert did == [("uncheck", "workExperience-4--currentlyWorkHere")] and out.reread


async def test_empty_entries_take_the_saved_jobs_in_order():
    out, did = await run(work(1) + work(2), History((GLOBEX, Work("Intern", "Initech", start="2017-01", end="2017-06"))))
    assert [c[2] for c in did if c[0] == "type"] == ["Data Analyst", "Globex Ltd", "Intern", "Initech"]


async def test_an_entry_that_could_be_two_jobs_is_asked_and_the_answer_is_used():
    twins = History((Work("Engineer", "Acme Labs", start="2021-07"), Work("Lead", "Acme Labs", start="2023-01")))
    fields = work(4, "Developer", "Acme Labs", "5/2020", "6/2020")
    out, did = await run(fields, twins)
    (q,) = out.unknown
    assert did == [] and q.text == "Which of your saved jobs is Workday's “Developer, Acme Labs, 5/2020”?"
    assert q.options == ("Engineer, Acme Labs (2021-07)", "Lead, Acme Labs (2023-01)", experience.LEAVE)
    out, did = await run(fields, twins, [E(q.text, q.options[1])])
    assert ("type", "workExperience-4--jobTitle", "Lead") in did and ("date", "workExperience-4--startDate", 1, 1, 2023) in did
    out, did = await run(fields, twins, [E(q.text, experience.LEAVE)])
    assert did == [] and out.unknown == ()


async def test_a_job_the_owner_did_not_save_is_never_overwritten():
    other = work(9, "Senior Engineer", "Umbrella", "1/2015", "2/2016")
    out, did = await run(work(4, "Senior Engineer", "Acme Labs", "7/2021", box=True) + other, History((ACME,)))
    assert did == [] and out.unknown == ()


async def test_education_is_matched_and_a_degree_finds_its_level():
    out, did = await run(school(1, "Example Inst of Technology", "") + school(2, "Hill High School", "Masters"),
                         History(education=(TECH, SCHOOL)), prompts={"education-1--fieldOfStudy": ("Computer Science", "Computer Engineering")})
    assert out.unknown == ()
    assert did == [("type", "education-1--schoolName", "Example Institute of Technology"), ("choose", "education-1--degree", "Bachelors"),
                   ("pick", "education-1--fieldOfStudy", "Computer Science"), ("choose", "education-2--degree", "High School")]


async def test_a_wrong_field_of_study_is_removed_before_the_right_one_is_chosen():
    out, did = await run(school(1, TECH.school, "Bachelors", "Dance"), History(education=(TECH,)),
                         prompts={"education-1--fieldOfStudy": ("Computer Science", "Computer Engineering")})
    assert did == [("unpick", "education-1--fieldOfStudy", "Dance"), ("pick", "education-1--fieldOfStudy", "Computer Science")]


async def test_a_degree_the_list_does_not_have_is_asked_for_that_school_only():
    fields = school(1, TECH.school, "", "Computer Science", degrees=("Level 5", "Level 6"))
    out, did = await run(fields, History(education=(TECH, SCHOOL)))
    (q,) = out.unknown
    assert did == [] and q.text == f"Education — Degree for {TECH.label}" and q.options == ("Level 5", "Level 6")
    out, did = await run(fields, History(education=(TECH, SCHOOL)), [E(q.text, "Level 6", kind="choice")])
    assert did == [("choose", "education-1--degree", "Level 6")]


async def test_without_saved_history_nothing_changes():
    out, did = await run(work(4, "Wrong", "Wrong", "1/2001", "1/2002"), History())
    assert did == [] and out.unknown == ()


# A prompt that takes one value has no search box while it holds one (live TIAA, PwC, Philips).

CSE = Education("Example University", "B.Tech", "Computer Science and Engineering", "2020", "2024")
FOS, UNI = "education-1--fieldOfStudy", "education-1--school"


class OneValue(Driver):
    """Prompts as Workday draws them: searching one that still holds a value fails."""

    def __init__(self, held, lists):
        super().__init__(lists)
        self.held = dict(held)

    async def prompt_options(self, f, search):
        if self.held.get(f.automation_id):
            raise FillError(f"Could not search the options of '{f.label}'")
        return tuple(self.results.get(f.automation_id, ()))

    async def remove_pill(self, f, label):
        assert self.held.pop(f.automation_id) == label

    async def choose_prompt(self, f, search, label):
        await self.prompt_options(f, search)
        self.held[f.automation_id] = label


async def one_value(field, lists, entries=()):
    others = [F("education-1--degree", "Degree", "choice", DEGREES, True, "Bachelors")]
    if field.automation_id != UNI:
        others.append(F("education-1--schoolName", "School or University", value="Example University"))
    d = OneValue({field.automation_id: field.value}, {field.automation_id: lists})
    out = await fill_step(d, StepView("My Experience", (*others, field), False), AnswerBank(list(entries), History(education=(CSE,))), no_sleep)
    return out, d.held.get(field.automation_id)


async def test_a_filled_prompt_is_cleared_before_the_saved_value_is_searched():
    out, now = await one_value(F(FOS, "Field of Study", "choice", value="Dance"), ("Computer Science and Engineering", "Computer Science"))
    assert out.unsupported is None and out.unknown == () and now == "Computer Science and Engineering"


async def test_what_workday_read_stays_when_the_list_lacks_the_saved_value():
    out, now = await one_value(F(FOS, "Field of Study", "choice", required=True, value="Computer Science"), ())
    assert out.unsupported is None and out.unknown == () and now == "Computer Science"


async def test_a_different_required_value_is_asked_and_put_back():
    out, now = await one_value(F(FOS, "Field of Study", "choice", required=True, value="Dance"), ("Drama", "Design"))
    assert out.unsupported is None and [q.options for q in out.unknown] == [("Drama", "Design")] and now == "Dance"


async def test_the_school_of_the_profile_is_right_even_when_another_company_needed_other_words():
    said = E("Education — School or University for B.Tech, Example University (2024)", "Example Institute Of Science & Technology ( Deemed University)")
    out, now = await one_value(F(UNI, "School or University", "choice", required=True, value="Example University"), (), [said])
    assert out.unsupported is None and out.unknown == () and now == "Example University"


async def test_a_value_workday_refused_is_never_kept():
    out, now = await one_value(F(FOS, "Field of Study", "choice", required=True, value="Computer Science", rejected=True), ("Drama",))
    assert len(out.unknown) == 1
