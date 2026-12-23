"""My work and education: saved entries, and suggestions read from the resume's text."""
from jobapp import history as H

RESUME = """Asha Rao
asha@example.com
Professional Experience
Senior Engineer | Acme Labs, Pune Jul 2021 - Present
• Built the ranking service used by every team in the company
• Cut its cost by a third
Data Analyst, Globex Ltd
03/2018 – 06/2021
• Reported on sales for the whole region
Education
B.Tech in Computer Science, Example Institute of Technology 2014 - 2018
"""


def test_entries_are_saved_in_order_and_replaced_as_a_whole(session):
    assert H.load(session) == H.History()
    first = H.History(work=(H.Work("Engineer", "Acme", start="2021-07", current=True), H.Work("Analyst", "Globex")),
                      education=(H.Education("Example Institute", "B.Tech", "Computer Science", "2014", "2018"),))
    H.save(session, first)
    assert H.load(session) == first
    H.save(session, H.History(work=first.work[1:]))
    assert H.load(session) == H.History(work=first.work[1:])


def test_suggestions_come_from_the_resumes_own_lines():
    got = H.suggest(RESUME)
    a, b = got.work
    assert (a.title, a.company, a.start, a.end, a.current) == ("Senior Engineer", "Acme Labs", "2021-07", "", True)
    assert a.location == "Pune" and a.description.splitlines()[0] == "Built the ranking service used by every team in the company"
    assert (b.title, b.company, b.start, b.end, b.current) == ("Data Analyst", "Globex Ltd", "2018-03", "2021-06", False)
    (e,) = got.education
    assert (e.degree, e.field, e.school, e.start, e.end) == ("B.Tech", "Computer Science", "Example Institute of Technology", "2014", "2018")


def test_a_resume_without_dates_or_sections_suggests_nothing():
    assert H.suggest("Asha Rao\nI like computers") == H.History() and H.suggest("") == H.History()


def test_lines_without_bullets_and_a_comma_after_the_degree_are_read_too():
    got = H.suggest("""Experience
Data Engineer — Acme Labs \xa0| \xa0Pune, India Jul 2023 – Present
Core Platform
Built the ranking service used by every team
in the company.
Cut its cost by a third.
Analyst — Globex
Jan 2021 – Jun 2023
Reported on sales for the whole region.
Education
B.Tech, Computer Science and Engineering — Example University \xa0|\xa0 CGPA: 9.1 / 10 \xa0|\xa0 2024
""")
    a, b = got.work
    assert (a.title, a.company, a.location) == ("Data Engineer", "Acme Labs", "Pune, India")
    assert a.description == "Core Platform\nBuilt the ranking service used by every team in the company.\nCut its cost by a third."
    assert (b.title, b.company, b.description) == ("Analyst", "Globex", "Reported on sales for the whole region.")
    assert got.education == (H.Education("Example University", "B.Tech", "Computer Science and Engineering", "", "2024", "9.1 / 10"),)
