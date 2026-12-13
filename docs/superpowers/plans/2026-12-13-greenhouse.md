# Greenhouse Source and Apply Robot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Discover jobs from Greenhouse boards and apply to Greenhouse jobs (own or handed off) with a dedicated robot.

**Architecture:** A new portal "greenhouse" with an httpx discovery adapter over the public Job Board API, a
`greenhouse_companies` list grown like Workday's, the Workday-only hand-off generalised to Workday + Greenhouse,
and a Playwright apply adapter on the embed form whose questions are planned from the API before the page opens.

**Tech Stack:** FastAPI, SQLAlchemy/SQLite, httpx, Playwright (headed Chrome, `BrowserManager`), React/Vite, pytest, vitest.

**Spec:** docs/superpowers/specs/2026-12-13-greenhouse-design.md

## Global Constraints
- No CAPTCHA solving, stealth, UA/header spoofing; a challenge stops the robot (failed + Take over).
- No AI-written answers, no cover letters; resume uploaded byte-for-byte.
- Gmail is read-only; only Greenhouse mail (sender domain greenhouse-mail.io or greenhouse.io) sent after the submit click.
- Default `portal_auto_apply.greenhouse = false`; PortalSettings "greenhouse": daily cap 10, gap 180–480 s.
- Board API hosts: `boards-api.greenhouse.io`, `boards-api.eu.greenhouse.io` only; each board at most once per 6 h.
- Never log the owner's answers, email or phone.

## Review Focus
1. A Naukri/LinkedIn job whose link is a Greenhouse job must route to the Greenhouse queue, not "company site".
2. A required question the bank cannot answer must ask the owner before any page opens.
3. A job removed from the board (404 on questions) must close the application, not fail repeatedly.
4. A security-code mail from another company or sent before submit must never be used.
5. A board token typed with spaces/case or pasted as any Greenhouse URL form must resolve to the same row.

---

### Task 1: URLs, external kind and the generalised hand-off

**Files:** Create `backend/jobapp/portals/greenhouse/__init__.py`, `backend/jobapp/portals/greenhouse/urls.py`;
Modify `backend/jobapp/portals/base.py`, `backend/jobapp/ingest.py`, `backend/jobapp/api/applications.py`,
`backend/jobapp/portals/linkedin/linkcheck.py`, `backend/jobapp/scanner.py`, `backend/jobapp/apply_queue.py`,
`backend/jobapp/models.py` (PORTALS, default portal_auto_apply), `backend/jobapp/api/schemas.py`;
Test `tests/portals/greenhouse/test_urls.py`, plus updated hand-off tests.

**Interfaces — Produces:**
- `GreenhouseJob(token: str, job_id: str, api_host: str)`; `parse_job_url(url) -> GreenhouseJob | None`;
  `parse_board(text) -> tuple[str, str] | None` (token, api_host) from a token or any board/job URL;
  `embed_url(job) -> str`; `api_base(token, api_host) -> str`.
- `external_kind(url)` returns `"greenhouse"` for Greenhouse job URLs. `HANDOFF_KINDS = ("workday", "greenhouse")`.
- `apply_portal(job)` returns `job.external_kind` when in HANDOFF_KINDS; `APPLY_PORTALS` gains "greenhouse".

- [ ] Tests: every URL form in the spec parses to the same (token, id, host); EU host maps to `boards-api.eu.greenhouse.io`;
  `parse_job_url("https://acme.com/careers?gh_jid=1")` is None; `external_kind` cases; `apply_portal` and `can_queue`
  for a Naukri job with a Greenhouse link return "greenhouse"/True; `store_match` queues such a job only when
  `auto_apply_for("greenhouse")`.
- [ ] Implement; replace each `== "workday"` hand-off test listed in the spec with HANDOFF_KINDS.
- [ ] `pytest -q` passes; commit.

### Task 2: Board list, discovery adapter, auto-add, wiring

**Files:** Modify `backend/jobapp/models.py` (GreenhouseCompany, seed PortalSettings "greenhouse"),
`backend/jobapp/ingest.py` (`_upsert_greenhouse_company` beside the Workday one), `backend/jobapp/main.py`;
Create `backend/jobapp/portals/greenhouse/adapter.py`, `tests/fixtures/greenhouse/board_jobs.json`;
Test `tests/portals/greenhouse/test_discover.py`.

**Interfaces — Produces:** `GreenhouseAdapter(session_factory, http, *, settings, browser, now, sleep)` with
`name = "greenhouse"`, `details_inline = True`, `discover(profile) -> list[JobPosting]`, `fetch_details`, `apply`.
`BOARD_INTERVAL = timedelta(hours=6)`.

- [ ] Tests (httpx MockTransport): postings fields from the fixture (portal_job_id `token:id`, html stripped,
  location text, posted_at); a 404 disables the board with "Not a Greenhouse board"; a 5xx backs off and keeps
  others; a board scanned < 6 h ago is skipped; storing a Naukri job with a Greenhouse link adds the board once
  (source "auto"); the default PortalSettings row exists.
- [ ] Implement; wire into `adapters` and `apply_adapters` in main; `ensure_columns`/`create_all` covers the table.
- [ ] `pytest -q` passes; commit.

### Task 3: Companies API, screen, labels, help

**Files:** Create `backend/jobapp/api/greenhouse.py`, `frontend/src/screens/GreenhouseCompanies.tsx` (+ test);
Modify `backend/jobapp/main.py` (router), `frontend/src/App.tsx` (route `/profile/greenhouse`),
`frontend/src/screens/ProfileHub.tsx` (link), `frontend/src/api/format.ts` / labels ("Greenhouse"),
`frontend/src/screens/ProfileEdit.tsx` (portal auto-apply row), `backend/jobapp/help/guide.md`.

- [ ] API tests: list; add by token or URL (validated with one board GET; 404 → 422 "Not a Greenhouse board");
  duplicate → 409; enable/disable; delete; owner-only.
- [ ] Screen test mirrors WorkdayCompanies.test.tsx (list, add, toggle, remove).
- [ ] Implement; vitest + build + pytest pass; commit.

### Task 4: Question planner

**Files:** Create `backend/jobapp/portals/greenhouse/plan.py`, `tests/fixtures/greenhouse/job_questions.json`;
Test `tests/portals/greenhouse/test_plan.py`.

**Interfaces — Produces:** `plan_answers(questions_json: dict, bank: AnswerBank, resume: Path) -> Plan` where
`Plan(fills: tuple[Fill, ...], unknown: tuple[Question, ...], blocker: str | None, used_entry_ids)` and
`Fill(field_id: str, kind: Literal["text","choice","multi","file","location"], value: str | tuple[str, ...])`.

- [ ] Tests: standard fields resolve from the bank; resume → file fill; select question resolves to an API option
  label; multi-select → tuple; required unknown → `unknown` with the API's options; optional unknown skipped;
  required cover letter → blocker "Cover letter required"; demographic questions answered only from the bank.
- [ ] Implement with the existing `AnswerBank` resolution used by Workday; commit.

### Task 5: Browser robot

**Files:** Create `backend/jobapp/portals/greenhouse/form.py`, `tests/fixtures/greenhouse/embed_form.html`
(saved from a public embed page, scripts removed); Modify `adapter.py` (`apply`), `backend/jobapp/gmail.py`
(`find_greenhouse_code(client, company, since)`); Test `tests/portals/greenhouse/test_apply.py`.

- [ ] Tests (Playwright on the fixture, network aborted): fills text, choice, multi, file and location fields by id;
  submit → confirmation → applied; field-error page → failed with the errors; a code page + fake Gmail →
  code typed → applied; code mail from another company or before submit ignored → failed "No Greenhouse code";
  reCAPTCHA challenge frame visible → failed with Take over reason; questions 404 → closed.
- [ ] Implement; screenshots/HTML on failure like Workday; commit.

### Task 6: Live check and finish
- [ ] Full `pytest -q`, vitest, build; back up the DB; restart; add one board from the owner's existing Greenhouse
  jobs (Capco, NiCE) and confirm a scan stores postings; commit.
