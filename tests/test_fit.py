from types import SimpleNamespace

from jobapp.fit import fit_for, job_skills


def job(title="Data Engineer", skills=(), description=""):
    return SimpleNamespace(title=title, skills=list(skills), description=description)


def test_listed_and_described_skills_are_merged_by_skill():
    names = [s.name for s in job_skills(job(skills=["PySpark", "Data Pipeline Design"],
                                           description="We use Spark, Airflow and dbt on AWS."))]
    assert names == ["Spark", "Data Pipeline Design", "Airflow", "dbt", "AWS"]


def test_fit_counts_skills_the_resume_names_by_any_name():
    j = job(skills=["Python", "Machine Learning", "Kubernetes", "dbt"])
    pct, missing = fit_for(j, "Built ML models in Python with pandas.")
    assert pct == 50 and missing == ["Kubernetes", "dbt"]


def test_no_resume_or_no_skills_gives_no_fit():
    assert fit_for(job(skills=["Python"]), "") == (None, [])
    assert fit_for(job(skills=[], description="great team"), "Python") == (None, [])


def test_missing_is_capped_at_six():
    j = job(skills=["Java", "Scala", "Rust", "Kotlin", "Swift", "Golang", "C++", "Python"])
    pct, missing = fit_for(j, "python")
    assert pct == 12 and len(missing) == 6


def test_unlisted_skill_matches_whole_words_only():
    pct, missing = fit_for(job(skills=["SQL"]), "NoSQL databases")
    assert pct == 0 and missing == ["SQL"]
