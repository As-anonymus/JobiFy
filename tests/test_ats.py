from jobapp import ats
from jobapp.ats import PastedJob, checks, coverage, extracted, score

_BULLETS = [
    "Built a demand forecasting model in Python that cut stock outs by 23% across 140 stores in two regions",
    "Designed SQL pipelines that load 4 million rows a day into the warehouse with automated quality checks",
    "Led a team of 5 analysts to ship a churn dashboard used every week by the sales leadership group",
    "Reduced monthly cloud spend by 18% by rewriting slow batch jobs and scheduling them outside peak hours",
    "Partnered with product managers to define experiment metrics and reviewed results with stakeholders each sprint",
    "Mentored junior colleagues on code review practice, testing habits and clear written documentation for handover",
    "Automated the weekly finance report, saving 6 hours of manual work and removing copy and paste errors",
    "Presented quarterly findings to directors and turned their questions into a prioritised analytics roadmap",
    "Migrated legacy spreadsheets into a shared reporting model so that every team read the same numbers",
    "Improved model accuracy from 71% to 84% through better features, careful validation and error analysis",
    "Wrote internal guides explaining how to request data, how long requests take and who approves access",
    "Interviewed candidates and helped design a practical take home exercise for analyst hiring each quarter",
]

GOOD = "\n".join([
    "Jane Doe",
    "jane.doe@example.com | +91 98765 43210 | linkedin.com/in/janedoe",
    "Summary",
    "Data scientist with seven years of experience turning messy business data into forecasts, dashboards and",
    "decisions that teams actually use, with a focus on clear communication and reliable, well tested pipelines.",
    "Experience",
    "Senior Data Scientist, Acme Retail Jan 2021 – Present",
    *[f"• {b}" for b in _BULLETS[:6]],
    "Data Analyst, Bright Logistics Jun 2017 – Dec 2020",
    *[f"• {b}" for b in _BULLETS[6:]],
    "Projects",
    "• Open source forecasting toolkit with 300 stars, used by small shops to plan weekly stock and staffing levels",
    "• Volunteer analytics for a food bank, matching 2 warehouses to demand so that fewer donations went to waste",
    "• Teaching notes on statistics for beginners, written in plain language and shared with 1,200 newsletter readers",
    "• Hackathon prototype that ranked 3rd of 40 teams by predicting late deliveries from simple shipment records",
    "Education",
    "Bachelor of Technology in Computer Science, State University of Engineering, graduated 2017 with honours",
    "Skills",
    "Python, SQL, statistics, forecasting, experiment design, data visualisation, stakeholder communication",
])


def by_key(text, pages=1):
    return {c.key: c for c in checks(text, pages)}


def test_good_resume_passes_every_check():
    got = checks(GOOD, 1)
    assert [c.key for c in got] == ["readable", "contact", "headings", "dates", "numbers", "length", "layout"]
    assert [c.max_points for c in got] == [20, 15, 20, 10, 15, 10, 10]
    assert all(c.status == "pass" for c in got), [(c.key, c.status) for c in got if c.status != "pass"]
    assert score(GOOD, 1)["format_score"] == 100


def test_scanned_pdf_fails_readable_with_fix():
    first = checks("", 1)[0]
    assert first.key == "readable" and first.status == "fail" and first.points == 0
    assert "text" in first.fix.lower()
    assert score("", 1)["format_score"] < 30


def test_missing_linkedin_is_warn_not_fail():
    c = by_key(GOOD.replace(" | linkedin.com/in/janedoe", ""))["contact"]
    assert c.status == "warn" and 0 < c.points < 15 and c.fix


def test_missing_email_fails_contact():
    assert by_key(GOOD.replace("jane.doe@example.com | ", ""))["contact"].status == "fail"


def test_missing_skills_heading_costs_points():
    c = by_key(GOOD.replace("\nSkills\n", "\n"))["headings"]
    assert c.status != "pass" and c.points < 20 and "Skills" in c.fix


def test_no_numbers_in_bullets_warns():
    plain = "\n".join(line if not line.startswith("•") else "• Worked closely with the team on many useful projects "
                      "and helped deliver them to a high standard every time" for line in GOOD.splitlines())
    c = by_key(plain)["numbers"]
    assert c.status in ("warn", "fail") and c.points < 15 and c.fix


def test_wrapped_bullets_without_symbols_count_numbers_on_later_lines():
    wrapped = []
    for line in GOOD.splitlines():
        if line.startswith("•"):
            words = line[2:].split()
            wrapped += [" ".join(words[:9]), " ".join(words[9:])]  # PDF text: no glyph, bullet split over two lines
        else:
            wrapped.append(line)
    c = by_key("\n".join(wrapped))["numbers"]
    assert c.status == "pass", c


def test_no_dates_fails_dates():
    text = GOOD.replace(" Jan 2021 – Present", "").replace(" Jun 2017 – Dec 2020", "")
    assert by_key(text)["dates"].status == "fail"


def test_three_pages_fails_length():
    c = by_key(GOOD, 3)["length"]
    assert c.status == "fail" and c.points == 0


def test_column_split_text_flags_layout():
    columns = GOOD + "\n" + "\n".join(["Python", "SQL", "Excel", "Tableau", "Leadership", "Spark"] * 8)
    assert by_key(columns)["layout"].status in ("warn", "fail")


def test_general_score_has_no_coverage():
    got = score(GOOD, 1)
    assert got["score"] == got["format_score"] and got["coverage"] is None
    assert got["matched"] == [] and got["missing"] == [] and len(got["checks"]) == 7


def test_job_mode_weights_60_40():
    job = PastedJob(title="", description="We need python, kubernetes and sql experience.")
    pct, matched, missing = coverage(job, GOOD)
    assert pct == 67 and missing == ["Kubernetes"] and set(matched) == {"Python", "SQL"}
    got = score(GOOD, 1, job)
    assert got["coverage"] == 67 and got["missing"] == ["Kubernetes"]
    assert got["score"] == round(0.6 * 67 + 0.4 * got["format_score"])


def test_job_without_skills_has_no_coverage():
    assert coverage(PastedJob(title="", description="Friendly team, nice office."), GOOD) == (None, [], [])


def test_extracted_without_doc_finds_sections_and_skills():
    got = extracted(GOOD, 1, None)
    titles = [s["title"] for s in got["sections"]]
    assert "Experience" in titles and "Education" in titles
    exp = next(s for s in got["sections"] if s["title"] == "Experience")
    assert len(exp["items"]) == 2 and exp["items"][0]["dates"] == "Jan 2021 – Present" and exp["items"][0]["bullets"] == 6
    assert got["name"] == "Jane Doe" and any("@" in c for c in got["contact"])
    assert "Python" in got["skills"] and got["words"] > 300 and got["pages"] == 1 and got["raw_text"] == GOOD


def test_extracted_with_doc_uses_its_sections():
    from jobapp.tailor import ResumeDoc
    doc = ResumeDoc.model_validate({"name": "Jane Doe", "contact": ["jane@x.com"], "sections": [
        {"title": "Work", "items": [{"heading": "Acme", "dates": "2020 – 2022", "bullets": ["a", "b"]}]}]})
    got = extracted(GOOD, 1, doc)
    assert got["sections"] == [{"title": "Work", "items": [{"heading": "Acme", "dates": "2020 – 2022", "bullets": 2}]}]
    assert got["contact"] == ["jane@x.com"]
    assert ats  # module import used


def test_a_year_range_is_not_a_phone_number():
    text = GOOD.replace(" | +91 98765 43210", "").replace("Jun 2017 – Dec 2020", "2017 - 2020")
    c = by_key(text)["contact"]
    assert c.status == "fail" and "phone" in c.fix


def test_a_hyphenated_phone_is_not_a_date_range():
    text = (GOOD.replace(" Jan 2021 – Present", "").replace(" Jun 2017 – Dec 2020", "")
            .replace("+91 98765 43210", "98765-43210"))
    assert by_key(text)["dates"].status == "fail"
    assert by_key(text)["contact"].status == "pass"


def test_combined_headings_count():
    text = GOOD.replace("\nSkills\n", "\nSkills & Interests\n").replace("\nEducation\n", "\nEducation & Certifications\n")
    assert by_key(text)["headings"].status == "pass"
