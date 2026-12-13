# Free matching and insights upgrades (no AI)

Owner approved 2026-12-13: features 1, 2, 3, 5, 6, 8 from the Leap comparison. No AI, no paid services.

## Why
Keyword matching misses jobs worded differently; Review gives no sense of fit; closed jobs linger;
Analytics doesn't show which keywords pay off; Naukri "recruiter viewed" never reaches the Tracker.

## Design
1. **Skill synonyms.** `backend/jobapp/skills.json`: groups of names for one skill
   (`["machine learning", "ml"]`). A profile keyword matches a job when any name in its group
   appears as a whole word. A keyword in no group matches as today. Keywords only: block words,
   locations and Naukri search queries are unchanged.
2+3. **Fit and missing skills.** `backend/jobapp/fit.py`. Job skills = the job's listed skills
   (Naukri) plus vocabulary skills found in title and description, de-duplicated by group.
   Covered = the skill (any of its names) appears in the default resume's text. Fit = covered / total
   as a percent; None when there is no resume text or no skills. Missing = up to 6 uncovered skills.
   Computed when a card is built (resume text cached by path + mtime); nothing stored. Shown on
   Review cards ("Fit 70%", "Missing: …") with a **Best fit** sort. Never filters a job.
5. **Closed jobs.** `CLOSED_REASON` skip (status skipped, event) for Review jobs (matched, queued,
   needs_answer):
   - Greenhouse: a job of a board fetched successfully in this scan that is no longer on the board.
   - Workday: at most 5 Review jobs per scan, each checked at most once a day (`link_checked_at`);
     HTTP 404/410 from the job's detail request means closed; anything else leaves it alone.
   The scan's stats carry `closed`.
6. **Insights.** `/api/analytics` gains `keywords` and `company_types`: for the applied cohort,
   per matched keyword / per company type: applied, replies, interviews.
   Shown as two tables on Analytics.
8. **Recruiter viewed.** First a passive probe of Naukri's applies page. If it carries a per-job
   "viewed" flag, a read during Naukri scans (at most every 6 h) adds a `viewed` event to applied
   Naukri jobs, shown in the Tracker. If it does not, the feature is dropped and reported.

## Non-goals
AI scoring; changing what gets filtered; new paid sources.
