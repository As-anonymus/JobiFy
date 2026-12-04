# Plan 2: Naukri Apply + Answer Bank Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Matched Naukri jobs are applied to on the Mac, either automatically or with one tap from Review. Unknown screening questions are asked on the phone once and saved to an editable answer bank. The plan also adds a per-profile minimum-CTC filter and the usability fixes from the owner's first live test.

**Architecture:**
- An `ApplyQueue` scheduler runs beside the existing `ScanScheduler`. Per portal, it takes `queued` applications one at a time and calls `NaukriAdapter.apply()`, which drives the real job page and its chatbot questions in the logged-in Chrome profile.
- A per-portal lock is shared with the scanner, so only one browser job runs per portal.
- A pure `AnswerBank` resolver maps portal questions to saved answers using aliases and `rapidfuzz`. An unknown question stops the apply before submitting and parks the job in Review → Needs answer.
- Naukri's apply DOM is unknown. It is first recorded from the owner applying manually (Task 5), and the selectors are isolated in one module.

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy 2 + SQLite, APScheduler 3, Playwright (installed Chrome), `rapidfuzz`, React 18 + TS + Vite PWA, vitest.

**Spec:** `docs/superpowers/specs/2026-12-04-job-app-design.md`. The sections that matter most are §7.3 (apply flow), §7.4 (answer bank), §7.6 (pacing), §7.8 (statuses) and §7.10 phase 3.

## Global Constraints

- **Runtime:**
  - Python 3.13 runs from the repo `.venv`, installed editable. uv is at `~/Library/Python/3.13/bin/uv`; use `--native-tls` for network commands.
  - Node is at `~/.local/node` and runs with `NODE_OPTIONS=--use-system-ca`.
  - Never disable TLS verification.
- **Network:** the server binds only to `127.0.0.1:8000`.
- **Access:** single owner. Every `/api/*` route except `/api/health` requires the owner session. The route-walk test enforces this.
- **Secrets:** macOS Keychain via `keyring` (service `jobapp`). Never write a secret to the repo.
- **Cost:** free/open-source only. No LLM in this plan.
- **Anti-detection:**
  - No fingerprint spoofing, stealth plugins, or CAPTCHA/OTP solving.
  - Chrome launches with extensions on (R27).
  - On a login wall or challenge, stop the portal and report.
  - Use human-ish delays between field fills: random 0.8–2.5 s.
- **Pacing defaults** (per portal, owner-editable, already stored in `PortalSettings`):
  - gap between applications: random 45–180 s
  - daily apply cap: 25 automated applies per local day
  - active hours: 09:00–21:00 Asia/Kolkata. Nothing runs outside them.
  - Pause stops all automation before the next job.
- **Naukri never uploads a resume.** It uses the resume already on the owner's Naukri profile.
- **Naukri jobs that redirect to a company site are never auto-applied.**
  - `external_kind == "other"` stays in Review as "Apply on company site".
  - `external_kind == "workday"` is also treated as company site until Plan 4.
- **No blind retries.** An unexpected form, timeout or challenge sets the job to `failed`, with a reason and a screenshot.
- **Timestamps** are UTC-aware. "Today" means the local day in Asia/Kolkata (`timeutil.local_day_bounds`).
- **Existing databases must keep working:** the owner's `data/jobapp.db` already has rows, so new columns are added by migration, never by recreating tables.
- **Commits:** commit at the end of each task. End every message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **An unknown question in the middle of the Naukri chatbot** must stop without submitting. The job goes to Needs answer with that exact question and its options. The next attempt replays saved answers and continues. Tests: Task 6 `test_unknown_question_stops_before_answering` and Task 3 `test_answers_requeue_with_priority`.
2. **The same job queued twice** (auto-queue plus a one-tap, or a double tap) is applied once. Test: Task 4 `test_job_applied_once_when_tapped_twice`.
3. **Cap reached, outside active hours, or paused:** queued jobs wait. They are never dropped or failed, and Home says why. Tests: Task 4 `test_cap_and_hours_and_pause_hold_queue`, and Task 7 `shows why the queue is waiting`.
4. **Login expires during an apply:** the job returns to `queued`, not `failed`. Portal health becomes `needs_login` and the queue stops until the owner logs in again. Test: Task 4 `test_login_wall_requeues_and_stops_portal`.
5. **The server restarts while a job is `applying`:** on startup it goes back to `queued`. The adapter checks "already applied" first, so a job that really went through is never applied twice. Tests: Task 4 `test_stale_applying_requeued_on_start` and Task 6 `test_already_applied_returns_applied`.

---

### Task 1: Schema migration + minimum-CTC filter

**Files:**
- Create: `backend/jobapp/migrate.py`, `backend/jobapp/salary.py`
- Modify:
  - `backend/jobapp/db.py` (`init_db` calls `ensure_columns`)
  - `backend/jobapp/models.py` (`Profile.min_ctc_lpa`, plus the Task 2–4 columns listed below)
  - `backend/jobapp/matching.py` (`ProfileSpec.min_ctc_lpa`, the CTC check)
  - `backend/jobapp/api/schemas.py` (`ProfileIn.min_ctc_lpa: int | None`, `ge=0`)
  - `Profile.to_spec`
- Test: `tests/test_migrate.py`, `tests/test_salary.py`, `tests/test_matching.py`, `tests/test_profiles_api.py`

**Interfaces:**
- Produces:
  - `ensure_columns(engine) -> list[str]`: adds every model column missing from an existing SQLite table with `ALTER TABLE … ADD COLUMN`, using the column's scalar default. Returns `"table.column"` names.
  - `parse_ctc_lpa(text: str) -> tuple[float, float] | None`
  - `ProfileSpec.min_ctc_lpa: int | None = None`
- New columns, all added in this task so there is one migration point:
  - `Profile.min_ctc_lpa: int | None`
  - `Application.pending_questions: JSON list` (default `[]`)
  - `Application.priority: bool` (default False)
  - `Application.last_error: str` (default "")
  - `Application.screenshot_path: str | None`
  - `PortalState.next_apply_at: datetime | None`

- [ ] **Step 1: Write the failing tests.**
  - `test_migrate.py::test_adds_missing_columns_and_keeps_rows`: create the `profiles` table with raw SQL without `min_ctc_lpa`, insert one row, run `init_db(engine)`. Assert:
    - the column exists
    - the row survives with `min_ctc_lpa` None
    - a second `ensure_columns` returns `[]`
  - `test_salary.py`, parametrized:
    - `"Not disclosed"` → None
    - `"12-18 Lacs PA"` → (12, 18)
    - `"4.5-7 Lacs P.A."` → (4.5, 7)
    - `"1-1.5 Cr PA"` → (100, 150)
    - `"15 Lacs PA"` → (15, 15)
    - `"₹ 8,00,000 - 12,00,000 P.A."` → (8, 12)
    - `""` → None
    - `"Best in industry"` → None
  - `test_matching.py`:
    - `test_ctc_below_minimum_rejected`: min 20; "12-18 Lacs PA" → None
    - `test_ctc_range_reaching_minimum_passes`: min 15; "12-18 Lacs PA" matches
    - `test_ctc_not_disclosed_always_passes`
    - `test_unparseable_ctc_passes`
    - `test_no_minimum_ignores_ctc`
  - `test_profiles_api.py::test_min_ctc_round_trip_and_rejects_negative` (−1 → 422)
- [ ] **Step 2:** Run `uv run pytest tests/test_migrate.py tests/test_salary.py tests/test_matching.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **`parse_ctc_lpa`:** find the numbers, and detect the unit word: "lac"/"lakh"/"lpa" means ×1, "cr"/"crore" means ×100, and plain rupee amounts at or above 10,000 are divided by 100,000. Commas are removed before parsing. Return (min, max).
  - **Matching:** add the check last among the hard filters in `evaluate`. Reject only when `spec.min_ctc_lpa` is set, the salary parses, and `max < min_ctc_lpa`.
  - **`ensure_columns`:** compare `Base.metadata` with `PRAGMA table_info`. JSON columns default to `'[]'`; bool columns default to 0.
- [ ] **Step 4:** Run the full `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit: `feat: schema migration helper and per-profile minimum CTC filter`.

### Task 2: Answer bank: model, resolver, seed, API

**Files:**
- Create: `backend/jobapp/answers.py`, `backend/jobapp/api/answers.py`
- Modify:
  - `backend/jobapp/models.py` (`AnswerEntry`; `ensure_defaults` seeds it)
  - `backend/jobapp/api/schemas.py`
  - `backend/jobapp/main.py` (include the router)
  - `pyproject.toml` (`rapidfuzz`)
- Test: `tests/test_answers.py`, `tests/test_answers_api.py`

**Interfaces:**
- Produces:
  - `AnswerEntry` (table `answer_entries`), with:
    - `id`
    - `label: str`
    - `answer: str = ""`
    - `aliases: JSON list[str]`
    - `kind: str = "text"` (text | number | yes_no | choice)
    - `sensitive: bool = False`
    - `usage_count: int = 0`
    - `updated_at`
  - `@dataclass(frozen=True) Question(text: str, kind: str = "text", options: tuple[str, ...] = ())`, where `kind` is text | number | choice | multi
  - `@dataclass(frozen=True) Resolved(entry_id: int, value: str | tuple[str, ...])`
  - `class AnswerBank`:
    - `__init__(entries: list[AnswerEntry])`, built from a snapshot
    - `resolve(q: Question) -> Resolved | None`
  - `record_answer(session, q: Question, answer: str) -> AnswerEntry`:
    - If the question resolves to an entry whose answer is blank, or resolves at all, update that entry's answer and add `q.text` to its aliases.
    - Otherwise create an entry with `label=q.text`, `aliases=[q.text]`, and `kind` mapped from `q.kind` (choice/multi → "choice"; number → "number").
  - Routes:
    - `GET /api/answers?q=`
    - `POST /api/answers` (201)
    - `PUT /api/answers/{id}`
    - `DELETE /api/answers/{id}` (204)
  - Schemas:
    - `AnswerIn{label, answer, aliases: list[str], kind: Literal[...], sensitive: bool}`
    - `AnswerOut(AnswerIn){id, usage_count, updated_at}`
- Resolver rules (thresholds fixed here):
  - `norm(s)`: lowercase, and non-alphanumerics become spaces, collapsed.
  - **Alias hit:** an alias with `len(norm(alias)) >= 3` that is a whole-word substring of `norm(q.text)`. The longest alias hit wins.
  - **Otherwise, fuzzy:** `rapidfuzz.fuzz.token_set_ratio(norm(q.text), norm(label or alias)) >= 90` picks the best entry.
  - An entry whose `answer.strip() == ""` never resolves.
  - **`kind == "number"`:** the answer must parse as a float, else None.
  - **`kind == "choice"`:**
    - An exact match (case-insensitive) with an option wins.
    - Then yes/no synonyms: yes / y / true / ok all map to the option "Yes"; no / n / false all map to "No".
    - Then `rapidfuzz.process.extractOne(answer, options, scorer=fuzz.WRatio)` with a score of at least 85.
    - Else None.
  - **`kind == "multi"`:** split the saved answer on ","; each part maps as for choice; if any part fails, return None.
- Seed: when the table is empty, `ensure_defaults` seeds these with blank answers.

  | Label | Aliases | Kind | Sensitive |
  |---|---|---|---|
  | Notice period | notice period, how soon can you join, joining time | text | |
  | Current CTC | current ctc, current salary, present ctc, current annual ctc | number | yes |
  | Expected CTC | expected ctc, expected salary, expected annual ctc | number | yes |
  | Total experience (years) | total experience, total years of experience, years of experience | number | |
  | Willing to relocate | relocate, relocation | yes_no | |
  | Authorised to work in India | authorized to work, authorised to work, work authorization | yes_no | |
  | Current location | current location, current city, where are you located | text | |

- [ ] **Step 1: Write the failing tests.**
  - `test_answers.py`:
    - `test_alias_hit_longest_wins`: "What is your expected CTC?" resolves to the Expected entry, not Current.
    - `test_fuzzy_label_match_at_90`
    - `test_blank_answer_never_resolves`
    - `test_number_requires_numeric`
    - `test_choice_maps_exact_yes_no_and_fuzzy`: "Immediately" → "Immediate joiner" at ≥85; "yes" → "Yes"
    - `test_choice_no_close_option_is_unknown`
    - `test_multi_all_parts_or_none`
    - `test_record_answer_fills_seeded_entry`: answering "Expected CTC (in lakhs)?" fills the seeded Expected CTC entry and adds the alias
    - `test_record_answer_creates_new_entry`
    - `test_seed_once`
  - `test_answers_api.py`:
    - CRUD round-trip
    - search by `q` over label and aliases
    - 404 on an unknown id
    - 401 without a session (the route-walk test also covers this)
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Run `uv add --native-tls rapidfuzz`, then implement.
- [ ] **Step 4:** Run the full `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit: `feat: answer bank with alias and fuzzy resolver, seed and API`.

### Task 3: Apply lifecycle: result types, auto-queue on match, apply and answer endpoints

**Files:**
- Modify:
  - `backend/jobapp/portals/base.py`
  - `backend/jobapp/ingest.py` (`store_match(..., auto_apply: bool)`)
  - `backend/jobapp/scanner.py` (pass `auto_apply`)
  - `backend/jobapp/models.py` (`Profile.auto_apply_for`)
  - `backend/jobapp/api/applications.py`
  - `backend/jobapp/api/schemas.py`
  - `backend/jobapp/chips.py`
- Test: `tests/test_ingest.py`, `tests/test_applications_api.py`, `tests/test_chips.py`

**Interfaces:**
- Produces, in `portals/base.py`:
  - `@dataclass(frozen=True) ApplyResult(outcome: Literal["applied", "needs_answer", "failed"], questions: tuple[Question, ...] = (), reason: str = "", screenshot: bytes | None = None, used_entry_ids: tuple[int, ...] = ())`
  - `class ApplyingAdapter(PortalAdapter, Protocol)`, with `async def apply(self, job: Job, bank: AnswerBank) -> ApplyResult`
  - `supports_apply(adapter) -> bool` (`hasattr(adapter, "apply")`)
- Produces, in `models.py`: `Profile.auto_apply_for(portal: str) -> bool`. It uses the `portal_auto_apply[portal]` value when the key is present and non-null, else `auto_apply`.
- `store_match(session, c, detail, now, auto_apply: bool = False) -> Application`:
  - It sets the status to `queued`, with an event `queued` whose source is `auto`, only when all of these hold: `auto_apply`, `job.external_kind is None`, and the adapter supports apply (the scanner decides this).
  - Otherwise the status is `matched`.
- Routes (all return `ApplicationCard`). Each queuing route calls `request.app.state.apply_queue.kick(job.portal)` when the queue exists.
  - `POST /api/applications/{id}/apply`:
    - allowed from `matched` or `failed`; sets status `queued`, `priority=True`, event `queued` with source `owner`
    - returns 409 "Apply on company site" when `job.external_kind` is set, and 409 from other statuses
  - `POST /api/applications/{id}/answers`:
    - body `AnswersIn{answers: list[{question: str, answer: str | list[str]}]}`
    - allowed from `needs_answer`
    - for each item, finds the matching `pending_questions` entry by text, else 422. Calls `record_answer`.
    - then sets `pending_questions=[]`, `priority=True`, status `queued`, event `answered` with source `owner`
  - `GET /api/applications/{id}/screenshot`: returns the PNG FileResponse, or 404
- `ApplicationCard` gains:
  - `pending_questions: list[{text, kind, options}]`
  - `last_error: str`
  - `has_screenshot: bool`
- `REVIEW_STATUSES` stays (`matched`, `needs_answer`). `queued`, `applying` and `failed` show in the Tracker.
- `chips_for` adds:
  - "queued" when status is queued
  - "applying" when status is applying
  - "failed" when status is failed
  - Keep `CHIP_ORDER` and add these after "matched" if that exists, else first.

- [ ] **Step 1: Write the failing tests.**
  - `test_ingest.py`:
    - `test_auto_apply_profile_queues_internal_job`
    - `test_auto_apply_never_queues_external_job`
    - `test_review_profile_stays_matched`
    - `test_portal_override_false_beats_profile_auto`
  - `test_applications_api.py`:
    - `test_one_tap_apply_queues_with_priority_and_kicks` (a fake `apply_queue` records `kick("naukri")`)
    - `test_apply_external_is_409`
    - `test_apply_from_failed_allowed`
    - `test_answers_requeue_with_priority`: needs_answer with one pending question; the answer is saved to the bank and the status is queued
    - `test_answers_unknown_question_422`
    - `test_screenshot_404_when_missing`
  - `test_chips.py`: chip cases for the new statuses
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the full `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit: `feat: apply lifecycle, auto-queue on match, one-tap apply and answer endpoints`.

### Task 4: ApplyQueue worker with pacing, cap, hours, pause, login handling; scan status on Home

**Files:**
- Create: `backend/jobapp/apply_queue.py`, `backend/jobapp/locks.py`
- Modify:
  - `backend/jobapp/scanner.py` (holds the portal lock; `scan_now` returns a reason)
  - `backend/jobapp/main.py` (wiring)
  - `backend/jobapp/api/settings.py` (`scan` returns `{started, reason}`; `resume` and `login-ok` kick the queue)
  - `backend/jobapp/api/home.py`
  - `backend/jobapp/api/schemas.py`
- Test: `tests/test_apply_queue.py`, `tests/test_scanner.py`, `tests/test_home_api.py`, `tests/helpers.py` (a `FakeApplyAdapter`)

**Interfaces:**
- `PortalLocks`: `get(portal) -> asyncio.Lock`, one lock per portal, shared by both schedulers.
- `ApplyQueue(session_factory, adapters, locks, rng=None, screenshots_dir: Path, sleep=asyncio.sleep)`, with:
  - `start()`: requeues stale `applying` jobs (event `requeued`, source `system`), then kicks every portal
  - `shutdown()`
  - `kick(portal)`: schedules an APScheduler date job `apply-<portal>` at `max(now, state.next_apply_at)`
  - `is_applying(portal) -> bool`
  - `queued_count(session, portal) -> int`
  - `wait_reason(session, portal) -> str | None`
- `_run(portal)`. Under the portal lock, it handles at most one job per run:
  1. Skip, without rescheduling, when paused or when health is `needs_login`.
  2. When outside active hours, reschedule at the next active start, with the same jitter as the scanner.
  3. When today's automated applies (events of kind `applied` with source == portal) are at or above `daily_apply_cap`, reschedule at the next local day's active start.
  4. Pick the next queued job, ordered by `priority desc`, `score desc`, `id`. Set it to `applying`, commit, then build the `AnswerBank` from all entries and call `adapter.apply(job, bank)` with a 5-minute timeout.
  5. Map the result:
     - **applied:** status `applied`, event `applied` with source = portal, and `usage_count += 1` for each `used_entry_ids`.
     - **needs_answer:** `pending_questions` saved, status `needs_answer`, event `needs_answer`, and the first question text as detail.
     - **failed:** status `failed`, `last_error=reason`, the screenshot written to `screenshots_dir/<app_id>-<epoch>.png` and its path saved, event `failed` with the reason as detail.
     - **`PortalNeedsLogin` raised:** the job goes back to `queued` (event `requeued`, detail "login required"), and health becomes `needs_login`.
     - **Any other exception, or the timeout:** `failed` with reason "Unexpected error: …", and the browser is dropped on timeout.
  6. Set `next_apply_at = now + uniform(gap_min_seconds, gap_max_seconds)` after every attempt, and reschedule if any job is still queued.
- `wait_reason` returns one of: "Paused", "Log in to Naukri on the Mac", "Outside active hours", "Daily cap reached", or None.
- `ScanScheduler.scan_now(portal) -> str` returns "started", "running", "paused", "inactive" or "needs_login". The endpoint returns `{"started": reason == "started", "reason": reason}`. `ScanScheduler.is_scanning(portal) -> bool`.
- The Home `portals[]` entry gains:
  - `scanning: bool`
  - `applying: bool`
  - `queued: int`
  - `queue_wait: str | None`
  - `last_new: int` (from `last_stats.new`, default 0)

- [ ] **Step 1: Write the failing tests** in `test_apply_queue.py`. Use the in-memory engine, `FakeApplyAdapter` (returns scripted `ApplyResult`s or raises), `no_sleep`, a seeded rng, and a fixed `now` patched through `jobapp.apply_queue.now_utc`.
  - `test_applies_highest_priority_first`
  - `test_applied_records_event_and_usage`
  - `test_needs_answer_saves_questions`
  - `test_failed_saves_reason_and_screenshot`
  - `test_login_wall_requeues_and_stops_portal`
  - `test_cap_and_hours_and_pause_hold_queue`: three sub-cases; each leaves the job `queued` with the expected `wait_reason`
  - `test_gap_sets_next_apply_at_within_range`
  - `test_stale_applying_requeued_on_start`
  - `test_job_applied_once_when_tapped_twice`: two kicks run concurrently, and the adapter is called once
  - `test_timeout_fails_job_and_drops_browser`

  In `test_scanner.py`: `test_scan_now_reasons`. In `test_home_api.py`: `test_home_reports_scanning_queue_and_wait_reason`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. In `main.py`:
  - create `PortalLocks` and pass it to both schedulers
  - set `app.state.apply_queue` (None when `scheduler_enabled` is false)
  - set `screenshots_dir = data_dir / "screenshots"`
- [ ] **Step 4:** Run the full `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit: `feat: paced apply queue with cap, active hours, pause and login handling`.

### Task 5: Record Naukri's apply flow (owner at the keyboard)

**Files:**
- Create:
  - `backend/jobapp/portals/naukri/apply_recorder.py`
  - `tests/fixtures/naukri/apply/` (scrubbed snapshots, committed in Step 4)

**Interfaces:**
- `python -m jobapp.portals.naukri.apply_recorder <job_url> [--out DIR]`:
  - Opens the job in the `naukri` profile, headed. Never clicks anything itself.
  - Runs until the owner closes the window, or for 10 minutes.
  - Saves:
    - every JSON response whose URL contains `apply`, `chatbot`, `workflow` or `questionnaire`, to `NN-<path>.json`
    - `page.content()` every 1.5 s when it changes, to `NN-page.html`
    - a screenshot alongside each HTML snapshot
  - The default output is `data/probe/apply-<jobId>/`, which is git-ignored.

- [ ] **Step 1:** Write the recorder. Test `test_recorder_filters_urls` covers the URL filter as a pure function `wanted(url: str) -> bool`.
- [ ] **Step 2: Owner step** (the controller coordinates it; the stop service step is only needed if the service is loaded):
  1. Stop the service.
  2. The owner picks two real jobs they want from Review: one ideally with screening questions, one without.
  3. For each, run the recorder, and the owner clicks **Apply** in the window and answers any questions themselves.
  4. Restart the service.
- [ ] **Step 3:** The implementer reads the captures and writes `docs/naukri-apply-notes.md`, with:
  - the apply button and its states: apply, already applied, company site
  - the chatbot container
  - how a question, its input kind and its options are rendered
  - the send/save control
  - the success marker
  - the JSON endpoint and fields that signal the outcome
- [ ] **Step 4:** Scrub the captures into fixtures.
  - Keep only the apply area: the button region and the chatbot drawer HTML, plus the outcome JSON.
  - Remove the owner's name, email, phone, profile IDs, tokens, cookies and any `sid` or `cvid` values. Replace answers the owner typed with placeholders.
  - Before committing, grep the fixtures for the owner's email, phone and name. Expected: no hits.
- [ ] **Step 5:** Commit: `feat: Naukri apply recorder and scrubbed apply-flow fixtures`.

### Task 6: NaukriAdapter.apply with an isolated selectors module

**Files:**
- Create:
  - `backend/jobapp/portals/naukri/selectors.py`
  - `backend/jobapp/portals/naukri/chatbot.py`
- Modify: `backend/jobapp/portals/naukri/adapter.py`
- Test: `tests/portals/naukri/test_chatbot.py`, `tests/portals/naukri/test_apply_browser.py` (marked `browser`)

**Interfaces:**
- `selectors.py` holds every selector and text marker from `docs/naukri-apply-notes.md`, each with a comment saying where it was observed.
- `class ChatbotPage(Protocol)`, with:
  - `async def current_question() -> Question | None`
  - `async def answer(q: Question, value) -> None`
  - `async def outcome() -> Literal["applied", "pending", "error"]`
- `PlaywrightChatbotPage(page)` implements it from the selectors.
- `async def run_chatbot(cb: ChatbotPage, bank: AnswerBank, delay, max_questions: int = 25) -> ApplyResult`:
  - Loop: read the question. If `bank.resolve` returns None, return `needs_answer((q,))` immediately, without typing anything. Otherwise call `delay()` (0.8–2.5 s), answer, and record the entry id.
  - Stop on the `applied` outcome.
  - More than `max_questions` gives `failed` with "Too many questions".
- `NaukriAdapter.apply(job, bank)`:
  1. Open `job.url`. A login wall, OTP prompt or CAPTCHA raises `PortalNeedsLogin`. These challenges are portal-wide (spec §7.3), so the queue stops for the whole portal rather than failing one job. Test: `test_captcha_or_otp_raises_needs_login`.
  2. "Already applied" returns `applied`.
  3. A company-site button returns `failed` with "Redirects to company site".
  4. Otherwise click Apply, then return either `applied` on an instant success or the result of `run_chatbot`.
  5. Any unexpected state returns `failed`, with the reason and `page.screenshot()`.
  6. The page is always closed.

- [ ] **Step 1: Write the failing tests** in `test_chatbot.py`, using a scripted `FakeChatbot`:
  - `test_unknown_question_stops_before_answering`: the fake records zero `answer` calls for that question
  - `test_known_questions_answered_then_applied`
  - `test_choice_and_multi_values_passed_through`
  - `test_too_many_questions_fails`
  - `test_used_entry_ids_reported`

  In `test_apply_browser.py`, use the installed Chrome headless with `page.set_content` on the Task 5 fixtures:
  - `test_reads_question_kind_and_options_from_fixture`
  - `test_already_applied_returns_applied`
  - `test_company_site_detected`
  - `test_success_marker_detected`
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q` and `uv run pytest -q -m browser`. Expected: all pass.
- [ ] **Step 5: Live check with the owner.**
  1. The owner picks one job they want in Review.
  2. Tap **Apply** in the app.
  3. Confirm the Tracker shows Applied and that Naukri shows "Applied" on the job page.
  4. If it ends in Needs answer, answer on the phone and confirm it completes.
- [ ] **Step 6:** Commit: `feat: Naukri apply via job page and chatbot, selectors isolated`.

### Task 7: Review, Tracker and Home UI for applying

**Files:**
- Modify:
  - `frontend/src/api/types.ts`
  - `frontend/src/components/JobCard.tsx`
  - `frontend/src/screens/Review.tsx`
  - `frontend/src/screens/ApplicationDetail.tsx`
  - `frontend/src/screens/Home.tsx`
  - `frontend/src/test/fixtures.ts`
- Create: `frontend/src/components/QuestionInput.tsx`
- Test: `Review.test.tsx`, `Home.test.tsx`, `ApplicationDetail.test.tsx`

**Interfaces** (matching Tasks 3–4):
- **JobCard:** the title is a link to `job.url` with `target="_blank" rel="noopener"`.
- **Review → Ready:** the buttons are **Skip** and **Apply**. Apply calls `POST /apply`, toasts "Queued — applying on the Mac", and invalidates `review` and `home`. External jobs show **Open company site** (a link) and **Mark applied** instead.
- **Review → Needs answer:**
  - Each pending question renders through `QuestionInput`: text and number show an input; choice shows single-select option pills; multi shows multi-select pills.
  - The note reads "Saved to your answer bank".
  - **Save & Apply** posts `/answers` and is disabled until every question has a value.
- **Tracker detail:** for `failed`, show `last_error`, the screenshot `<img src="/api/applications/{id}/screenshot">` when `has_screenshot`, and a **Retry** button that posts `/apply`.
- **Home:**
  - **Scan now** shows **Scanning…**, disabled, while `scanning`. Home polls every 3 s while any portal is scanning or applying.
  - When scanning turns from true to false, toast "{last_new} new matches".
  - A scan response with `started: false` toasts the reason, mapped as: running → "Already scanning", paused → "Paused", inactive → "Outside active hours", needs_login → "Log in to Naukri on the Mac".
  - Each portal card shows "{queued} queued" and `queue_wait` when it is set.

- [ ] **Step 1: Write the failing tests:**
  - `Review.test.tsx`:
    - `apply queues and toasts`
    - `external job shows company site link and mark applied`
    - `needs answer renders choice pills and posts answers`
    - `save and apply disabled until all answered`
    - `title links to the posting`
  - `Home.test.tsx`:
    - `scan shows scanning then new-match toast`
    - `shows why the queue is waiting`
    - `scan not started toasts reason`
  - `ApplicationDetail.test.tsx`: `failed shows reason screenshot and retry`
- [ ] **Step 2:** Run `npm test`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `npm test` and `npm run build`. Expected: pass.
- [ ] **Step 5:** Commit: `feat(frontend): one-tap apply, answer questions, scan status, failed retry`.

### Task 8: Answer bank screen; profile CTC field and company-type pills

**Files:**
- Create: `frontend/src/screens/AnswerBank.tsx`, `frontend/src/screens/AnswerBank.test.tsx`
- Modify:
  - `frontend/src/App.tsx` (route `/more/answers`)
  - `frontend/src/screens/More.tsx` (enable the Answer bank row)
  - `frontend/src/screens/ProfileEdit.tsx`
  - `frontend/src/api/types.ts`
  - `frontend/src/test/fixtures.ts`
- Test: `AnswerBank.test.tsx`, `ProfileEdit.test.tsx`, `More.test.tsx`

**Interfaces:**
- **AnswerBank** (mockup screen 5):
  - a search box (`GET /api/answers?q=`)
  - a list showing label, answer, and "Used N× · matches “a”, “b”"
  - a sensitive answer shows `••••` until tapped
  - a blank answer shows "Not answered yet"
  - an **Edit** sheet with label, answer, aliases (`TagInput`), a kind select and a sensitive toggle; Save does a PUT
  - **Delete** with an in-page confirm, then DELETE
  - **+ Add**, which does a POST
- **ProfileEdit:**
  - **Minimum CTC (LPA)**: an optional number input, sent as `min_ctc_lpa`, with an empty value sent as null. The hint reads "Jobs showing a lower salary are skipped. 'Not disclosed' always passes."
  - **Company types** become toggle pills for exactly: Foreign MNC, Indian MNC, Corporate, Startup, Others. Stored values are matched case-insensitively. No selection means all.

- [ ] **Step 1: Write the failing tests:**
  - `AnswerBank.test.tsx`:
    - `lists and masks sensitive`
    - `reveal on tap`
    - `edit saves via PUT`
    - `delete confirms then deletes`
    - `search queries server`
  - `ProfileEdit.test.tsx`:
    - `min ctc sends number and empty sends null`
    - `company type pills toggle and preselect case-insensitively`
  - `More.test.tsx`: `answer bank row navigates`
- [ ] **Step 2:** Run `npm test`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `npm test` and `npm run build`. Expected: pass.
- [ ] **Step 5:** Commit: `feat(frontend): answer bank screen, minimum CTC, company type pills`.

### Task 9: Search-fix follow-ups and setup doc

**Files:**
- Modify:
  - `backend/jobapp/portals/naukri/adapter.py`
  - `backend/jobapp/matching.py`
  - `backend/jobapp/portals/naukri/filters.py`
  - `docs/setup.md`
- Test: `tests/portals/naukri/test_adapter.py`, `tests/test_matching.py`, `tests/portals/naukri/test_filters.py`

**Interfaces:**
- `_pick_keywords` drops blanks and removes case-insensitive duplicates before picking.
- In `discover`, a `PortalError` on the second keyword keeps the first keyword's postings: log it and return what was found. `PortalNeedsLogin` still raises.
- When every location in a profile is stray, both the URL and `_location_ok` treat the profile as having no locations.
- `docs/setup.md`, Google step:
  - The OAuth consent screen can stay in **Testing** with the owner added under Test users. Publishing is optional.
  - Remove the "In production is required" wording.
  - Add a note to leave the JavaScript origins field empty and put the callback under **Authorised redirect URIs**.
  - Add the local test redirect `http://127.0.0.1:8000/auth/callback`.

- [ ] **Step 1: Write the failing tests:**
  - `test_pick_keywords_dedupes_and_drops_blanks`
  - `test_second_keyword_error_keeps_first_results`
  - `test_all_stray_locations_mean_no_location_filter`
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement, and edit the doc.
- [ ] **Step 4:** Run the full `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit: `fix: keyword picking, partial search results, stray locations; setup doc OAuth testing mode`.
