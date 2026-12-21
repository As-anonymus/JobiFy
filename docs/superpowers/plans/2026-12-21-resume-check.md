# Resume Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Resume tab that scores the resume (general or against a job), shows what was read, suggests fixes, and lets
the owner edit it by chatting with the AI, then Update (new default version) or Export (download).

**Architecture:** A pure scoring module `ats.py` (no AI). A new router `api/resume_check.py` that reuses `tailor.py`
(ResumeDoc, extract_text, unsupported, changed_bullets, render_pdf, page_count) and `resume_versions.py`
(next_number, versions_dir, set_default). Chat sessions live in `app.state.resume_chats` like tailor drafts. One new
React screen.

**Tech Stack:** FastAPI, SQLAlchemy, pypdf, Playwright (render), React/TS, TanStack Query, vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-resume-check-design.md`

## Global Constraints
- All routes owner-only: `APIRouter(prefix="/api/resume-check", dependencies=[Depends(require_owner)])`.
- v1 (the uploaded original) is never modified; Update writes `data/.../versions/v{n}.pdf` exactly as previewed.
- The AI key never appears in responses, logs or errors (use `configured_client` and `AIError` messages only).
- Hints reused verbatim: `CONNECT_AI_HINT`, `CHOOSE_MODEL_HINT`, `tailor.INVALID_REPLY`, `tailor.LONGER_THAN_ONE_PAGE`.
- Limits: chat message ≤ 2000 chars, ≤ 30 turns per session, session TTL 60 min, ≤ 5 sessions, job text ≤ 8000 chars,
  ≤ 8 AI suggestions.
- Job mode score = round(0.6 × coverage + 0.4 × format score). Format score = sum of check points (max 100).
- `app_id` in request bodies means an Application id (same as `/api/jobs/{app_id}/tailor`).
- Release as 1.17.0 through the normal release flow.

## Review Focus
- Scanned/image-only PDF (no text): `/score` returns 200 with "Text is readable" failed and the fix; `/chat` start
  returns 422 "Couldn't read text from this resume". — test in Task 1 and Task 3.
- An AI reply that changes the name/contact or adds a skill the owner never mentioned: shown as warnings, draft still
  updates; a skill the owner stated in a chat message is **not** flagged. — test in Task 3.
- A local model replying with non-JSON: 502 `INVALID_REPLY`, the current draft and turn count unchanged. — Task 3.
- Server restarted / session older than 60 min mid-chat: 410 "Chat expired — start again"; the UI clears the chat and
  shows that message. — Tasks 3 and 4.
- Update pressed twice (double tap on phone): one version, same number returned. — Task 3.

---

### Task 1: Scoring and extraction — `ats.py`

**Files:**
- Create: `backend/jobapp/ats.py`
- Test: `tests/test_ats.py`

**Interfaces:**
- Consumes: `fit.job_skills(job) -> list[Skill]`, `fit._named`, `skills.skills_in(text) -> list[int]`,
  `skills.display_name(i)`, `tailor.ResumeDoc`.
- Produces:
  - `@dataclass Check(key: str, label: str, status: Literal["pass","warn","fail"], points: int, max_points: int, fix: str | None)`
  - `checks(text: str, pages: int) -> list[Check]` — the 7 checks in spec order with keys
    `readable, contact, headings, dates, numbers, length, layout`, max points `20,15,20,10,15,10,10`.
  - `coverage(job, text: str) -> tuple[int | None, list[str], list[str]]` — (percent, matched, missing); None when
    the job has no skills.
  - `score(text: str, pages: int, job=None) -> dict` → `{"score", "format_score", "coverage", "checks": [asdict],
    "matched", "missing"}`; `coverage/matched/missing` are `None/[]/[]` without a job.
  - `extracted(text: str, pages: int, doc: ResumeDoc | None) -> dict` → `{"name", "contact": [str], "sections":
    [{"title", "items": [{"heading", "dates", "bullets": int}]}], "skills": [str], "words": int, "pages": int,
    "raw_text": str}`. With `doc`, sections come from it; without, from a heading heuristic (lines matching the
    heading synonyms start a section; lines with a date range start an item).
  - `@dataclass PastedJob(title: str, description: str, skills: list[str] = field(default_factory=list))` — a duck-typed
    job for `job_skills`; check which attributes `fit.job_skills` reads and give PastedJob those.

- [ ] **Step 1: Write failing tests** in `tests/test_ats.py`, using a fixture `GOOD` (≈400 words: email, phone,
  linkedin.com/in/x, headings Summary/Experience/Education/Skills, two roles with "Jan 2020 – Present" style dates,
  half the bullets containing numbers):
  - `test_good_resume_passes_every_check`: `all(c.status == "pass" for c in checks(GOOD, 1))` and
    `score(GOOD, 1)["format_score"] == 100`.
  - `test_scanned_pdf_fails_readable_with_fix`: `checks("", 1)[0]` has `status == "fail"`, `points == 0`, and
    `"text" in fix.lower()`; `score("", 1)["format_score"] < 30`.
  - `test_missing_linkedin_is_warn_not_fail`: drop the LinkedIn line → contact `status == "warn"`, `0 < points < 15`.
  - `test_missing_skills_heading_costs_points` and `test_no_numbers_in_bullets_warns`.
  - `test_three_pages_fails_length`.
  - `test_job_mode_weights_60_40`: a `PastedJob` whose description names python, kubernetes, sql where GOOD has
    python and sql → `coverage == 67`, `missing == ["Kubernetes"]`, `score == round(0.6*67 + 0.4*format_score)`.
  - `test_extracted_without_doc_finds_sections_and_skills`: section titles include "Experience" and "Education";
    `"Python" in skills`; `words` > 300; `raw_text == GOOD`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_ats.py` → FAIL (module missing).
- [ ] **Step 3: Implement `ats.py`** to the interfaces above. Each failed or warned check gets a one-sentence fix in plain
  words (e.g. headings: "Use standard headings: Experience, Education, Skills"). Layout heuristic: warn when more than
  30% of non-empty lines are ≤ 3 words (column/table split), fail above 50%.
- [ ] **Step 4: Run** the same command → all pass.
- [ ] **Step 5: Commit** `feat(resume-check): rule-based ATS checks, keyword coverage and extraction`.

### Task 2: Score, suggestions and job picker API

**Files:**
- Create: `backend/jobapp/api/resume_check.py`
- Modify: `backend/jobapp/main.py` (import and `include_router`; `app.state.resume_chats = {}` and
  `app.state.resume_chat_saved = {}` beside `tailor_drafts`)
- Test: `tests/test_resume_check_api.py`

**Interfaces:**
- Consumes: Task 1 `score`, `extracted`, `PastedJob`; `configured_client`; `tailor.extract_text`, `tailor.page_count`.
- Produces:
  - `class Target(BaseModel): version: int | None = None; app_id: int | None = None; job_text: str | None = None`
  - `_resume(session, settings, version: int | None) -> tuple[ResumeVersion, bytes, str, int]` (row, pdf bytes, text,
    pages): the default version when None; 404 "Version not found" / 404 "Resume not found" when the row or file is
    missing. Text is cached per (path, mtime) like `tailor._original_text`.
  - `_job(session, target) -> object | None`: Application.job for `app_id` (404 "Job not found"), `PastedJob` for
    `job_text` (422 when > 8000 chars), else None.
  - `POST /score` → `ats.score(...) | {"extracted": ats.extracted(text, pages, doc_from(version))}`, where
    `doc_from` is `ResumeDoc.model_validate(version.content_json)` or None.
  - `POST /suggest` → `{"suggestions": [{"title", "detail"}]}` (≤ 8). System prompt: suggest changes grounded only in
    the resume, never invent facts, reply only with JSON `{"suggestions":[...]}`; the user message carries the resume
    text, the failed checks' fixes, and the job description fenced as data (reuse `tailor.build_messages`' fencing
    style). Bad JSON → 502 `INVALID_REPLY`.
  - `GET /jobs?q=` → up to 20 `{"app_id", "title", "company"}`, newest first, title/company `ilike` q.

- [ ] **Step 1: Write failing tests** (reuse the `ready` fixture pattern from `tests/test_tailor.py`: fake keyring, AI
  over `httpx.MockTransport`, `extract_text` and `page_count` monkeypatched):
  - `test_score_general_uses_default_version`: response has `score == format_score`, `coverage is None`, 7 checks,
    and `extracted.raw_text` equals the patched text.
  - `test_score_against_app_and_pasted_text`: with `app_id` → `coverage` int and `missing` list; with `job_text` →
    same keys; `job_text` of 8001 chars → 422.
  - `test_score_unknown_version_404`.
  - `test_suggest_returns_at_most_8_and_hides_key`: the mock returns 10 → 8 returned; `KEY not in r.text`.
  - `test_suggest_without_ai_409` → detail `CONNECT_AI_HINT`.
  - `test_jobs_search` → filters by q, at most 20.
  - `test_routes_require_owner`: an unauthenticated client gets 401 on `/api/resume-check/score`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_resume_check_api.py` → FAIL.
- [ ] **Step 3: Implement** the router and the main.py wiring.
- [ ] **Step 4: Run** → pass.
- [ ] **Step 5: Commit** `feat(resume-check): score, suggestions and job picker endpoints`.

### Task 3: Chat editor, undo/reset, export, update

**Files:**
- Modify: `backend/jobapp/api/resume_check.py`
- Test: `tests/test_resume_check_api.py`

**Interfaces:**
- Consumes: Task 2 `_resume`, `_job`, `Target`; `tailor.unsupported`, `tailor.changed_bullets`, `tailor.parse_doc`,
  `tailor.render_pdf`, `resume_versions.next_number`, `versions_dir`, `set_default`.
- Produces:
  - `@dataclass Chat(version: int, app_id: int | None, job_text: str | None, original: str, docs: list[ResumeDoc],
    pdfs: list[bytes], said: list[str], provider: str | None, model: str | None, created: float)`.
  - `CHAT_TTL_S = 60 * 60`, `MAX_CHATS = 5`, `MAX_MESSAGE = 2000`, `MAX_TURNS = 30`,
    `CHAT_EXPIRED = "Chat expired — start again"`, `NO_TEXT = "Couldn't read text from this resume"`.
  - `POST /chat` (Target) → `{"session_id"}`. If the version has `content_json`, docs = [it], rendered once;
    otherwise docs = [] and the first turn also structures the resume. Empty text → 422 `NO_TEXT`. Needs AI → 409 hints.
  - `POST /chat/{id}` `{message}` → `{"reply", "score": ats.score(...), "changed", "warnings", "pdf_url", "turns"}`.
    The AI must reply `{"reply": str, "resume": ResumeDoc}`; parse with a wrapper that validates `resume` through
    `tailor.parse_doc`. Truth check: `tailor.unsupported(original + "\n" + "\n".join(said + [message]), doc)`.
    `changed` = `changed_bullets(text_of(previous_doc) or original, doc)`. Render → append doc and pdf, append the
    message to `said`. On `AIError`/`TailorError` → 502 with the message, nothing appended. Score text = the plain
    text of the new doc (join name, contact, summary, sections, items, bullets with newlines), pages from `page_count`.
  - `POST /chat/{id}/undo` / `POST /chat/{id}/reset` → the same shape as a turn for the now-current doc (`reply` ""),
    or 409 "Nothing to undo".
  - `GET /chat/{id}/pdf?download=0|1` → the current PDF; `attachment; filename="resume.pdf"` when download=1.
  - `POST /chat/{id}/update` → `{"number"}`: writes `v{n}.pdf` (the current pdf bytes), adds a `ResumeVersion(label=
    "Edited in Resume check" or f"Edited in Resume check for {job.title}", job_id=None, content_json, provider, model,
    prompt=None)`, then `set_default`. Idempotent per (session id, len(docs)) via `app.state.resume_chat_saved`, under
    a lock. 409 "Make a change first" when no doc yet.
  - `DELETE /chat/{id}` → 204.

- [ ] **Step 1: Write failing tests:**
  - `test_chat_turn_returns_score_changes_and_pdf`: start from v1, send "make the summary shorter" → 200, `turns == 1`,
    `score.format_score` int, `pdf_url` GET is `application/pdf`.
  - `test_stated_fact_not_flagged_unstated_is`: the mock reply adds "Kubernetes" → warning contains it; a fresh chat
    whose message says "I know Kubernetes" → no warning for it.
  - `test_non_json_reply_502_keeps_draft`: after one good turn the mock returns "sorry" → 502 `INVALID_REPLY`; GET pdf
    returns the first turn's bytes; the next good turn reports `turns == 2`.
  - `test_undo_and_reset`: two turns → undo returns the first doc's score; reset → back to start; undo at start → 409.
  - `test_update_creates_default_version_once`: update twice → same `number`; exactly one new `ResumeVersion`;
    `is_default` is true and all others are false; the file bytes equal the previewed PDF; the original resume file is
    unchanged.
  - `test_update_before_any_change_409`.
  - `test_expired_chat_410`: monkeypatch `_now` past `CHAT_TTL_S` → 410 `CHAT_EXPIRED` on turn, pdf and update.
  - `test_empty_resume_text_422_on_start`.
  - `test_message_too_long_422` (2001 chars) and `test_turn_cap_429_after_30`.
  - `test_download_sets_attachment`.
- [ ] **Step 2: Run** the test file → new tests FAIL.
- [ ] **Step 3: Implement** to the interfaces.
- [ ] **Step 4: Run** the test file, then the full suite (command in Task 5) → pass.
- [ ] **Step 5: Commit** `feat(resume-check): AI chat editor with undo, export and update to a new default version`.

### Task 4: Frontend — Resume tab

**Files:**
- Create: `frontend/src/api/resumeCheck.ts`, `frontend/src/screens/ResumeCheck.tsx`,
  `frontend/src/screens/ResumeCheck.test.tsx`
- Modify: `frontend/src/components/nav.ts` (add `{ to: "/resume", label: "Resume", icon: FileCheck }` before Profile),
  `frontend/src/App.tsx` (route `/resume`), `frontend/src/screens/ResumeVersions.tsx` (link "Check and improve →
  /resume"), `frontend/src/App.test.tsx` / `TabBar` tests if they count tabs.

**Interfaces:**
- Consumes: Task 2/3 endpoints; `apiGet`, `apiSend` from `api/client.ts`; `useResumeVersions`, `versionsKey` from
  `api/resume.ts`.
- Produces: types `Check`, `ScoreResult`, `Extracted`, `TurnResult`; hooks `useScore(target)`, `useSuggest()`,
  `useJobSearch(q)`, `useChat()` (start, send, undo, reset, update, discard as mutations; update invalidates
  `versionsKey`).

Screen layout (top to bottom): version select (default preselected) · segmented "General | Against a job" (job mode:
search box listing `/jobs?q=` results, plus a "Paste a description" textarea) · score ring (big number, plus a
"Keywords 67%" chip in job mode) · checks list (pass/warn/fail icon, label, fix) · missing keywords chips ·
`<details>` "What we read from your resume" (name, contact, sections with items, skills chips, words/pages, a nested
`<details>` "Raw text" in a `<pre>`) · "Get AI suggestions" button → cards each with "Ask AI to do this" · chat
(bubbles, textarea + Send, Undo, Reset, draft link "Preview PDF", "What changed" before/after list, warnings in amber)
· sticky bottom actions **Export** (opens `pdf?download=1`) and **Update** (confirm dialog: "Robots will upload this
resume from now on." plus the warnings list; on success a toast "Saved as v{n} and set as default").

- [ ] **Step 1: Write failing tests** in `ResumeCheck.test.tsx` (mock fetch like `Review.test.tsx`):
  - renders score and checks for General; switching to "Against a job" and picking a job shows the keyword chip and
    missing keywords;
  - the "What we read" details expands to show section titles and the raw text;
  - "Ask AI to do this" on a suggestion sends it as a chat message and shows the reply and the new score;
  - Update shows the confirm with the warnings and posts once; the toast shows `v3`;
  - a 410 on send clears the chat and shows "Chat expired — start again";
  - nav has a Resume tab linking to `/resume`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/screens/ResumeCheck.test.tsx` → FAIL.
- [ ] **Step 3: Implement** the hooks and the screen, using the existing app styles (cards, chips, buttons as in
  `ResumeVersions.tsx` / `JobDetails.tsx`).
- [ ] **Step 4: Run** `npx vitest run` (all) → pass; then `NODE_OPTIONS=--use-system-ca npm run build` → OK.
- [ ] **Step 5: Commit** `feat(resume-check): Resume tab with score, what we read, suggestions and chat editor`.

### Task 5: Release 1.17.0

**Files:** `pyproject.toml`, `frontend/package.json`, `frontend/package-lock.json` (lines 3 and 9), `CHANGELOG.md`.

- [ ] **Step 1:** Full Python suite: `.venv/bin/python -m pytest -q -p no:cacheprovider tests --ignore=tests/portals
  --deselect tests/test_takeover_browser.py::test_a_frame_arrives_and_a_tap_and_typing_land` → all pass; `npx vitest
  run` → all pass.
- [ ] **Step 2:** Bump to 1.17.0, add the CHANGELOG section, build the frontend.
- [ ] **Step 3:** With 0 in-flight applications, back up `data/jobapp.db` to `data/backups/jobapp-2026-12-21-before-1.17.0.db`,
  `launchctl kickstart -k gui/$(id -u)/com.jobapp.server`, poll `/api/health`, then call `/api/resume-check/score`
  live and check that it returns a score for the real default resume.
- [ ] **Step 4:** Commit `feat(resume-check): …; release 1.17.0`, then do the JobiFy release flow (diff, leak-grep, apply
  to main, bump the README version, push main + windows-support, create the GitHub release, merge into the local
  windows-support worktree).
