# Free matching and insights — plan

Spec: docs/superpowers/specs/2026-12-13-free-matching-insights-design.md. Executed inline (owner's "simple"
precedent), one reviewer at the end.

- Task 1: skills.json + `skill_names(keyword)`; `_score` matches any name. Tests: tests/test_matching.py.
- Task 2: fit.py `job_skills(job)`, `fit(job_skills, resume_text) -> (pct|None, missing)`; resume text cache;
  `ApplicationCard.fit`, `.missing_skills`; Review card + Best fit sort. Tests: tests/test_fit.py,
  tests/api, frontend Review/JobCard tests.
- Task 3: closed sweep — scanner calls `adapter.sweep_closed(session, now)` when present; Greenhouse
  and Workday implementations. Tests: greenhouse/workday adapter tests, test_scanner.
- Task 4: analytics keywords/company_types + Analytics tables. Tests: tests/api/test_analytics.py,
  Analytics.test.tsx.
- Task 5: Naukri applies probe, then (if viable) viewed read + Tracker event.
