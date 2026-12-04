# Plan 3: Workday automation, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to carry out this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Discover matching jobs on the Workday career sites the owner watches, starting with Deutsche Bank. Apply to them inside the app's own Chrome, creating the candidate account automatically and reading the verification email from Gmail. Also hand Naukri jobs that redirect to Workday over to the same adapter.

**Architecture:**
- A `WorkdayAdapter` implements the existing `ApplyingAdapter` protocol, so the Plan 2 scanner, apply queue, answer bank, pacing, circuit breaker and UI carry it unchanged.
- **Discovery** loads each watched company's careers page in the persistent Chrome profile and captures the page's own `/wday/cxs/{tenant}/{site}/jobs` JSON. There is no raw API hammering and no header spoofing. Companies are spaced apart and backed off on HTTP 429.
- **Applying** uses Workday's "Autofill with Resume" path, then a generic step engine. It reads each step's required fields by `data-automation-id`, fills them from the answer bank, and stops before Next/Submit when anything is unknown.
- **Gmail** is a small read-only client. It uses the Gmail REST API over httpx with a refresh token in Keychain.

**Tech stack:** the existing FastAPI, SQLAlchemy/SQLite, APScheduler, Playwright (`channel="chrome"`, R27 flags), httpx with truststore, keyring, rapidfuzz, React/Vite/react-query. No new runtime dependencies.

**Spec:** `docs/superpowers/specs/2026-12-04-job-app-design.md`. Workday is §7.3, §7.6, §7.9 and phase 5 in §7.10. The owner's decisions are dated 2026-12-05 (below).

**Owner decisions (2026-12-05):**
- Build read-only Gmail access now, so verification links are read automatically.
- One resume for every application: `Resume_Person.pdf`, byte-for-byte.
- Voluntary disclosures go through the answer bank: ask once, then reuse.
- The first watched company is **Deutsche Bank** (Pune, Bengaluru). The list is editable from the phone by careers-site URL.
- Workday stays in review mode by default (spec §9).

## Global Constraints

- No fingerprint spoofing, no stealth plugins, no User-Agent or header spoofing, no CAPTCHA or OTP solving. On a CAPTCHA, stop and report (spec §4, §7.6).
- Never disable TLS verification. Every outbound HTTPS call goes through `jobapp.tls.use_system_trust()` / truststore.
- The server binds only to 127.0.0.1. Every new `/api/*` route is owner-only (`require_owner`). The route-walk test in `tests/test_auth.py` must cover them.
- Secrets live only in Keychain (keyring service `jobapp`):
  - `gmail_refresh_token`
  - `workday_password:<tenant>`

  They are never logged, never returned by any API, and never committed.
- The Gmail scope is exactly `https://www.googleapis.com/auth/gmail.readonly`. The app reads only messages from Workday senders, and stores nothing from them except the verification URL it opens.
- The resume is uploaded byte-for-byte from `Settings.resume_path`, which defaults to `<data_dir>/resume/Resume_Person.pdf`. It is never modified.
- Workday is in review mode by default: the profile's `portal_auto_apply["workday"]` defaults to `False`.
- Discovery spacing:
  - one careers-page load per company per scan
  - 60–180 s random gap between companies
  - after HTTP 429 or a block, that company backs off ×2 per consecutive failure, starting at 30 min and capped at 6 h
  - there are no retries within a scan
- Submit is clicked only on the Review step, only after every earlier step passed with no unknown required field. The flow never submits blind.
- All selectors and text markers live in `portals/workday/selectors.py`. Each one has a comment naming where it was observed: a recording or a fixture.
- Fixtures must be scrubbed of the owner's personal data before commit: name, email, phone, address, password, tokens and typed answers.
- Applying to real jobs and recording the owner's session require the owner's explicit go-ahead (Tasks 2, 5 and 9).
- Don't merge or push. Work stays on the local branch. Don't delete or recreate `data/jobapp.db`.

## Review Focus

1. **A step has a required field the bank can't answer.** The adapter stops before clicking Next or Submit and returns `needs_answer` with every unknown required field on that step. Nothing is submitted. (Task 6 test `test_unknown_required_field_stops_before_next`.)
2. **The resume file is missing or unreadable.** The result is `failed` with "Resume file not found: <path>" *before* any sign-in or account creation. When the file is present, the uploaded bytes equal the file. (Task 7 tests `test_missing_resume_fails_before_signin`, `test_resume_uploaded_byte_for_byte`.)
3. **The verification email never arrives within 180 s.** The result is `failed` with "Verify your email for <company>: no Workday email within 3 min". The stored password is kept, and the next attempt signs in instead of creating an account. (Task 7 test `test_verification_timeout_keeps_password`.)
4. **A tenant returns 429 or a block page.** Only that company is skipped and backed off. Other companies and Naukri are unaffected, and nothing is retried within the same scan. (Task 3 test `test_429_backs_off_one_company_only`.)
5. **The same Workday job is seen both through a Naukri redirect and through the watched-company scan.** It produces one application. If the second one would otherwise apply, it is recognised as already applied. (Task 8 test `test_naukri_redirect_and_watch_dedupe`.)

---

### Task 1: Watched companies (model, URL parsing, API, resume path)

**Files:**
- Create: `backend/jobapp/portals/workday/__init__.py`, `backend/jobapp/portals/workday/urls.py`, `backend/jobapp/api/workday.py`
- Modify: `backend/jobapp/models.py`, `backend/jobapp/migrate.py` (via `ensure_columns` / `create_all`), `backend/jobapp/config.py` (`resume_path`), `backend/jobapp/main.py` (router)
- Test: `tests/portals/workday/test_urls.py`, `tests/api/test_workday_companies.py`

**Interfaces:**
- `WorkdaySite(host: str, tenant: str, site: str)` is a frozen dataclass.
  - `base_url` is `f"https://{host}"`.
  - `jobs_api` is `f"https://{host}/wday/cxs/{tenant}/{site}/jobs"`.
- `parse_careers_url(url: str) -> WorkdaySite`.
  - Accepts `https://<tenant>.wd<N>.myworkdayjobs.com/[<locale>/]<site>[/...]`.
  - The tenant is the first host label.
  - Raises `ValueError("Not a Workday careers URL")` otherwise.
- Model `WorkdayCompany` (table `workday_companies`):
  - `id`, `name: str`, `careers_url: str` (unique), `host`, `tenant`, `site`
  - `source: str` ("owner" | "naukri"), `enabled: bool = True`
  - `last_scan_at`, `next_scan_at`, `fail_streak: int = 0`, `last_error: str = ""`, `created_at`
- `Settings.resume_path: Path`, default `data_dir / "resume" / "Resume_Person.pdf"`.
- Routes:
  - `GET /api/workday/companies` returns the list.
  - `POST /api/workday/companies` takes `{name, careers_url}`. It returns 201, or 422 on a bad URL, or 409 on a duplicate.
  - `PATCH /api/workday/companies/{id}` takes `{enabled}`.
  - `DELETE /api/workday/companies/{id}` returns 204.
  - The response never includes passwords.

- [ ] **Step 1: Write the failing tests**
  - `test_parse_careers_url_variants`:
    - `https://db.wd3.myworkdayjobs.com/en-US/DBWebSite` → `("db.wd3.myworkdayjobs.com", "db", "DBWebSite")`
    - `https://db.wd3.myworkdayjobs.com/DBWebSite/job/Pune/X_R1` gives the same triple
    - `https://example.com/jobs` raises `ValueError`
  - `test_company_crud_and_duplicate_409`
  - `test_bad_url_422`
  - `test_routes_owner_only`, through the existing route-walk test
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/portals/workday tests/api/test_workday_companies.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. The new table is created by `create_all` on start, so the live DB gains it without data loss.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5:** Commit with `feat(workday): watched companies list and careers URL parsing`.

### Task 2: Discovery probe and fixtures (owner-free, controller runs it once)

**Files:**
- Create: `backend/jobapp/portals/workday/probe.py`, `tests/fixtures/workday/` (`jobs_search.json`, `job_detail.json`, `README.md`)
- Test: `tests/portals/workday/test_probe.py`

**Interfaces:**
- `wanted(url: str) -> bool` is true for `/wday/cxs/` JSON URLs.
- `async main(argv) -> int` takes `<careers_url> [--q TEXT] [--out DIR]`. It opens `careers_url?q=<TEXT>` in `BrowserManager(data_dir(), headless=False).context("workday")`, saves every wanted JSON response as `NN-<slug>.json`, then opens the first posting's page and saves its detail JSON. It exits after 60 s or when the window closes.
  - It never clicks Apply and never signs in.
  - Exit code 2 means "Chrome profile in use (is the app server running?)", the same as the Naukri recorder.

- [ ] **Step 1:** Write the failing test `test_probe_wanted_filters_urls`. Then implement and commit with `feat(workday): passive discovery probe`.
- [ ] **Step 2: Controller live step.** Stop the server. Run the probe once on `https://db.wd3.myworkdayjobs.com/en-US/DBWebSite --q "data scientist"`; correct the site name from the live page if it differs. Restart the server.
- [ ] **Step 3:** Copy one search response and one detail response into `tests/fixtures/workday/`. These are public job data, but check them for any cookie or session values anyway.
  - Write `README.md` recording the real field names seen: `jobPostings[].title/externalPath/locationsText/postedOn/bulletFields`, `total`, and `jobPostingInfo.*`.
  - If the probe also saw a 429 or a block page, save that body as `blocked.html` or `429.json`.
- [ ] **Step 4:** Commit with `test(workday): discovery fixtures from live probe`.

### Task 3: WorkdayAdapter discovery and details

**Files:**
- Create: `backend/jobapp/portals/workday/parse.py`, `backend/jobapp/portals/workday/adapter.py`
- Modify: `backend/jobapp/main.py` (adds `"workday": WorkdayAdapter(browser, session_factory)` to `adapters`)
- Test: `tests/portals/workday/test_parse.py`, `tests/portals/workday/test_adapter_discover.py`

**Interfaces:**
- `parse_posted_on(text: str, now: datetime) -> datetime | None`:
  - "Posted Today" → `now`
  - "Posted Yesterday" → `now - 1d`
  - "Posted N Days Ago" → `now - N d`
  - "Posted 30+ Days Ago" → `now - 30d`
  - anything else → `None`
- `parse_jobs(company: WorkdayCompany, body: dict, now) -> list[JobPosting]`:
  - `portal="workday"`
  - `portal_job_id=f"{tenant}:{req_id}"`, where `req_id` is the first `bulletFields` entry that looks like a requisition id. Fall back to the last path segment of `externalPath`.
  - `url=f"{base_url}/en-US/{site}{externalPath}"`
  - `company=company.name`
  - `location_text=locationsText`
- `parse_detail(body: dict) -> JobDetail`:
  - the description is `jobPostingInfo.jobDescription` with tags stripped
  - `external_url=None`
  - `complete=True`
- `WorkdayAdapter.name = "workday"`.
- `WorkdayAdapter.discover(profile)`:
  - Loops over enabled companies whose `next_scan_at <= now`, with a random 60–180 s gap between them (injectable `sleep` and `rng`).
  - Per company, it loads the careers page with `?q=<profile.keywords[0]>` and captures the jobs JSON response.
  - A 429, a block page or a missing JSON response raises an internal per-company failure. That sets `fail_streak += 1`, `next_scan_at = now + min(30 min × 2^(streak-1), 6 h)` and `last_error`, then moves to the next company.
  - Success resets `fail_streak` and `last_error`, and sets `last_scan_at`.
  - It raises `PortalError` only if *every* company failed.
- `fetch_details(posting)` opens `posting.url` and captures the detail JSON.

- [ ] **Step 1: Write the failing tests** from the Task 2 fixtures:
  - `test_parse_jobs_fields`
  - `test_parse_posted_on_variants`
  - `test_parse_detail_strips_html`
  - `test_429_backs_off_one_company_only` (Review Focus 4). Two companies, a fake page source returning 429 for A and fixture JSON for B. Postings come back from B only; A gets `fail_streak == 1` and `next_scan_at == now + 30 min`. A second discover in the same scan window skips A.
  - `test_all_companies_failing_raises_portal_error`
  - `test_no_companies_returns_empty`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Page loading sits behind a small `PageSource` protocol, so tests use a fake and production uses `BrowserManager.context("workday")`. Use the same capture pattern as `portals/naukri/adapter.py:_capture_json`.
- [ ] **Step 4:** Run the full suite. Expected: all pass. Matching through `matching.evaluate` already filters on location and keywords.
- [ ] **Step 5:** Commit with `feat(workday): discovery via careers page JSON with per-company backoff`.

### Task 4: Read-only Gmail connection

**Files:**
- Create: `backend/jobapp/gmail.py`, `backend/jobapp/api/connections.py`
- Modify:
  - `backend/jobapp/auth.py`, adding routes `/auth/gmail/connect` and `/auth/gmail/callback`
  - `backend/jobapp/config.py`, adding `set_secret(name, value)` and `delete_secret(name)`
  - `scripts/set-secret.sh`
  - `docs/setup.md`, adding the Gmail API and scope steps
- Test: `tests/test_gmail.py`, `tests/api/test_connections.py`

**Interfaces:**
- `GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"`.
- `/auth/gmail/connect` is owner-only. It redirects to Google with:
  - `scope="openid email " + GMAIL_SCOPE`
  - `access_type=offline`, `prompt=consent`, `include_granted_scopes=true`
  - `login_hint=<owner_email>`
  - redirect to `{public_base_url}/auth/gmail/callback`
- `/auth/gmail/callback` checks the token's verified email equals the owner, stores `refresh_token` as `gmail_refresh_token`, then redirects to `/more`. A wrong account gives 403, and nothing is stored.
- `GmailClient(client_id, client_secret_getter, refresh_token_getter, http: httpx.AsyncClient)`:
  - `async def search(q: str, max_results: int = 10) -> list[str]` returns message ids.
  - `async def get_text(msg_id) -> tuple[str, str, str]` returns `(from, subject, body_text_and_html_decoded)`.
  - Access tokens are refreshed through `https://oauth2.googleapis.com/token` and cached in memory until expiry.
- `extract_workday_links(body: str, host: str) -> list[str]` returns `https` links whose host equals `host` or ends with `.myworkdayjobs.com` / `.myworkday.com`, de-duplicated, in order.
- `async def find_verification_link(client, host: str, since: datetime, timeout_s=180, poll_s=10, sleep=asyncio.sleep) -> str | None`:
  - The query is `from:(myworkday.com OR myworkdayjobs.com OR workday.com) newer_than:1d`.
  - Messages with an internal date before `since` are ignored.
  - It returns the first link whose path or query contains one of `verify`, `activate`, `confirm`, `validate` (case-insensitive).
- `GET /api/connections` returns `{google: true, gmail: {connected: bool}, workday_tenants: [{tenant, has_password}]}`. It never returns secret values.

- [ ] **Step 1: Write the failing tests**, with httpx `MockTransport`:
  - `test_refreshes_access_token_once_and_caches`
  - `test_search_and_get_text_decodes_base64url_parts`
  - `test_extract_workday_links_filters_hosts`
  - `test_find_verification_link_ignores_older_messages`
  - `test_find_verification_link_times_out_returns_none`, using a fake sleep
  - `test_gmail_callback_wrong_account_403_stores_nothing`
  - `test_connections_never_leaks_secrets`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Add the owner steps to `setup.md`:
  1. Google Cloud: enable the **Gmail API**.
  2. OAuth consent screen → Data access: add the `gmail.readonly` scope. Testing mode with the owner as a test user is fine.
  3. Phone: More → Connections → Connect Gmail.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5:** Commit with `feat(gmail): read-only Gmail connection for Workday verification links`.

### Task 5: Workday credentials, candidate seeds, apply recorder, owner recording

**Files:**
- Create: `backend/jobapp/portals/workday/accounts.py`, `backend/jobapp/portals/workday/apply_recorder.py`, `docs/workday-apply-notes.md`, `tests/fixtures/workday/apply/`
- Modify: `backend/jobapp/models.py` (`ANSWER_SEED`, plus an idempotent top-up that adds only missing labels)
- Test: `tests/portals/workday/test_accounts.py`, `tests/portals/workday/test_apply_recorder.py`, `tests/test_answers.py` (seed)

**Interfaces:**
- `generate_password(rng=secrets.SystemRandom()) -> str`: 16 characters, at least one upper, one lower, one digit and one special character from `!@#$%^&*`.
- `get_or_create_password(tenant) -> tuple[str, bool]`: returns the password and whether it was created, stored as `workday_password:<tenant>`.
- `has_password(tenant) -> bool`.
- New blank seed entries, each with aliases, added only if missing:
  - First name, Last name, Phone number, Phone device type ("Mobile"), Country phone code
  - Address line 1, City, State, Postal code, Country
  - How did you hear about us
- The disclosure questions are *not* seeded. They arrive as real questions and go through the bank (owner decision).
- Recorder: `python -m jobapp.portals.workday.apply_recorder <job_url>`.
  - Passive, like `portals/naukri/apply_recorder.py`.
  - Before opening, it prints a password generated with `get_or_create_password(tenant)`, so the account the owner creates matches what the app will use.
  - Saves DOM snapshots and screenshots every 1.5 s on change, plus all `/wday/` JSON.

- [ ] **Step 1: Write the failing tests:**
  - `test_password_policy_and_keychain_roundtrip`, with keyring backed by a fake
  - `test_seed_topup_adds_missing_only_and_keeps_answers`
  - `test_recorder_wanted_filters_urls`
- [ ] **Step 2:** Implement, run the full suite, and commit with `feat(workday): account passwords, candidate seeds, passive apply recorder`.
- [ ] **Step 3: Owner step (needs the owner's go-ahead).**
  1. The owner picks one Deutsche Bank job they want.
  2. The controller stops the server and runs the recorder.
  3. The owner applies by hand, using **Autofill with Resume** and the printed password for **Create Account**.
  4. The owner clicks the verification email link themselves, so the format is captured.
  5. The controller reads that one verification email with `GmailClient` (owner present) and records its sender, subject and link shape in the notes.
  6. Restart the server.
- [ ] **Step 4:** Write `docs/workday-apply-notes.md`, covering what was observed:
  - sign-in and create-account fields with their `data-automation-id`s
  - the verification email (sender, subject, link pattern)
  - the Autofill-with-Resume upload input
  - each step's title and required-field markup per input kind: text, dropdown (`button[aria-haspopup=listbox]` style), radio, checkbox, date, multiselect
  - the Next/Save-and-Continue and Submit controls
  - the Review step marker, the success marker, the already-applied marker, and any CAPTCHA seen

  Mark everything not seen as unobserved. Save scrubbed fixtures: replace the name, email, phone, address, password and typed answers with `<...>` placeholders.
- [ ] **Step 5:** Run a leak grep over the fixtures for the owner's name, email, phone and city, plus `password`. No hits allowed. Commit with `docs(workday): observed apply flow notes and scrubbed fixtures`.

### Task 6: Step engine (read and fill one Workday step)

**Files:**
- Create: `backend/jobapp/portals/workday/selectors.py`, `backend/jobapp/portals/workday/form.py`
- Test: `tests/portals/workday/test_form.py` (pure), `tests/portals/workday/test_form_browser.py` (marked `browser`, uses headless Chrome with `set_content` on Task 5 fixtures, the dead proxy `127.0.0.1:9`, and the R27 flags, like `tests/portals/naukri/test_apply_browser.py`)

**Interfaces:**
- `FieldView(automation_id: str, label: str, kind: Literal["text","number","choice","multi","checkbox","date","file"], options: tuple[str, ...], required: bool, value: str)`.
- `StepView(title: str, fields: tuple[FieldView, ...], is_review: bool)`.
- `async def read_step(page) -> StepView`.
- `async def fill_step(page, step: StepView, bank: AnswerBank, delay) -> FillOutcome`.
  - `FillOutcome = (filled: tuple[int, ...] /* entry ids */, unknown: tuple[Question, ...], unsupported: str | None)`.
  - It fills only required fields whose `value` is empty, so Autofill values are never overwritten.
  - It skips the file field.
  - A `choice` field is filled only via `Resolved` mapped to an existing option.
  - It types only into `text` and `number` fields.
  - A `date` field is unsupported unless the bank value parses as `DD/MM/YYYY` or `YYYY-MM-DD`.
  - It collects *all* unknowns on the step before returning, and when anything is unknown it fills nothing.
- Never click Next or Submit inside `fill_step`. The caller decides.

- [ ] **Step 1: Write the failing tests:**
  - `test_unknown_required_field_stops_before_next` (Review Focus 1). No navigation controls are clicked, and `unknown` lists every unresolved required field.
  - `test_prefilled_fields_not_overwritten`
  - `test_choice_maps_to_existing_option_or_unknown`
  - `test_optional_fields_left_alone`
  - `test_reads_fixture_steps_kinds_and_options` (browser)
  - `test_fills_text_and_dropdown_in_fixture` (browser)
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement from `docs/workday-apply-notes.md`. Every selector goes in `selectors.py` with its source comment.
- [ ] **Step 4:** Run the full suite plus `-m browser`. Expected: all pass.
- [ ] **Step 5:** Commit with `feat(workday): step reader and bank-driven filler`.

### Task 7: WorkdayAdapter.apply

**Files:**
- Modify: `backend/jobapp/portals/workday/adapter.py`, `backend/jobapp/portals/workday/selectors.py`
- Test: `tests/portals/workday/test_apply.py` (fake page driver), `tests/portals/workday/test_apply_browser.py` (marked `browser`, fixture-routed, dead proxy)

**Interfaces:**
- `WorkdayAdapter.apply(job, bank) -> ApplyResult`. The target URL is `job.url` when `job.portal == "workday"`, else `job.external_url` (the Naukri handoff). The order:
  1. **Resume check first.** If `Settings.resume_path` is not a readable file, return failed "Resume file not found: <path>".
  2. **Open the job page.** A CAPTCHA means failed with "CAPTCHA on <company> — apply manually" plus a screenshot. It is per tenant, so it is not `PortalNeedsLogin`. An already-applied marker returns `applied`. A page whose requisition id differs from the job's returns failed "Page is not this job".
  3. **Click Apply, then sign in or create the account.**
     - With `has_password(tenant)`: sign in. A wrong password gives failed "Workday sign-in failed for <company>".
     - Otherwise: `get_or_create_password`, then create the account with `Settings.owner_email`, then `find_verification_link(host, since=click_time)` and open the link in the same context.
     - No link gives failed "Verify your email for <company>: no Workday email within 3 min". The password is kept.
     - Gmail not connected gives failed "Connect Gmail in More → Connections to finish <company> sign-up".
  4. **Choose Autofill with Resume.** Set the file input to `resume_path` and wait for the parse.
  5. **Loop the steps, at most 12.** For each step: `read_step`, then `fill_step` (pacing delay 0.8–2.5 s per field).
     - Unknown fields mean `needs_answer` with those questions. Never click Next.
     - Unsupported means failed with the reason and a screenshot.
     - Otherwise click Next and wait for the step title to change, with a 20 s timeout. If the title doesn't change, check for an inline error and fail with its text plus a screenshot.
  6. **On the Review step only:** click Submit and wait for the success marker, 30 s. Return `applied`. Without the marker, fail with "Submitted but no confirmation seen" plus a screenshot. That gets a distinct reason so the owner checks.
  7. **The page is always closed** in `finally`. The whole flow has a 280 s deadline, inside the queue's 300 s.
- `apply` exists on the class, so `supports_apply` becomes true.

- [ ] **Step 1: Write the failing tests:**
  - `test_missing_resume_fails_before_signin` (Review Focus 2)
  - `test_resume_uploaded_byte_for_byte` (browser). The routed upload body equals `resume_path` bytes.
  - `test_verification_timeout_keeps_password` (Review Focus 3)
  - `test_existing_password_signs_in_not_creates`
  - `test_unknown_on_step_three_returns_needs_answer_without_next`
  - `test_submit_only_on_review_step`
  - `test_already_applied_returns_applied`
  - `test_captcha_fails_job_not_portal`
  - `test_wrong_requisition_fails_without_apply`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the full suite plus `-m browser`. Expected: all pass.
- [ ] **Step 5:** Commit with `feat(workday): apply with account creation, Gmail verification and step engine`.

### Task 8: Naukri → Workday handoff and routing

**Files:**
- Modify: `backend/jobapp/apply_queue.py`, `backend/jobapp/api/applications.py`, `backend/jobapp/ingest.py`, `backend/jobapp/chips.py`, `backend/jobapp/api/schemas.py`
- Test: `tests/test_apply_queue.py`, `tests/api/test_applications.py`, `tests/test_ingest.py`

**Interfaces:**
- `apply_portal(job) -> str` returns `"workday"` when `job.external_kind == "workday"`, else `job.portal`.
  - The queue uses that portal's adapter, lock, cap, gap, active hours and breaker.
  - `applied` events record `source=apply_portal(job)`.
- `POST /apply` allows `external_kind == "workday"`. Other external kinds stay 409.
- When a Naukri job with `external_kind == "workday"` is stored, a `WorkdayCompany` is upserted from `parse_careers_url(external_url)` with `source="naukri"` and `name=job.company`. Invalid URLs are ignored.
- Dedupe (Review Focus 5): a Workday posting whose `url` (normalised, query dropped) or requisition id matches an existing Naukri job's `external_url` is not stored as a new application. A Naukri job pointing at a Workday URL already stored from the watch list is not stored either.
- The card and detail field is `portal_label`: "Naukri", "Workday", "Naukri → Workday" or "Naukri → company site".

- [ ] **Step 1: Write the failing tests:**
  - `test_queue_routes_naukri_workday_job_to_workday_adapter_and_cap`
  - `test_apply_route_allows_workday_external_only`
  - `test_naukri_workday_redirect_adds_company_source_naukri`
  - `test_naukri_redirect_and_watch_dedupe`
  - `test_portal_label_values`
- [ ] **Step 2:** Run, implement, run the full suite.
- [ ] **Step 3:** Commit with `feat(workday): Naukri→Workday handoff, routing and dedupe`.

### Task 9: Phone UI, then the live check

**Files:**
- Create: `frontend/src/screens/WorkdayCompanies.tsx`, `frontend/src/screens/Connections.tsx`, plus their tests
- Modify:
  - `frontend/src/App.tsx`, adding routes `/more/workday` and `/more/connections`
  - `frontend/src/screens/More.tsx`
  - `frontend/src/components/JobCard.tsx` (shows `portal_label`)
  - `frontend/src/api/types.ts`
  - `frontend/src/test/fixtures.ts`
- Test: `WorkdayCompanies.test.tsx`, `Connections.test.tsx`, `More.test.tsx`

**Interfaces:**
- **Workday companies screen:**
  - A list showing the name, the source ("added via Naukri"), the last scan and the `last_error`.
  - An enabled switch that PATCHes.
  - Delete, with an in-page confirm.
  - **+ Add company**: name plus careers URL. Show the server's 422 message inline.
- **Connections screen:**
  - Google: connected.
  - Gmail: Connected, or a **Connect Gmail** button that navigates to `/auth/gmail/connect`.
  - Workday tenants: each tenant with "account ✓" when it has a password. Never show the password.
- The Pacing Naukri/Workday switch already exists. Confirm Workday values save.
- Style follows `src/theme.css` (Plan 2 Task 10 look). No new UI libraries.

- [ ] **Step 1: Write the failing tests:**
  - `lists companies and toggles enabled`
  - `add shows server validation error`
  - `delete confirms first`
  - `gmail connect button navigates`
  - `tenant shows account tick without secret`
  - `job card shows Naukri → Workday label`
- [ ] **Step 2:** Implement. Run `npm test` and `npm run build`. Commit with `feat(frontend): Workday companies and Connections screens`.
- [ ] **Step 3: Live check with the owner (needs the go-ahead).**
  1. Connect Gmail from the phone.
  2. Add Deutsche Bank by URL.
  3. Scan now: Workday matches appear in Review.
  4. The owner taps **Apply** on one Deutsche Bank job they want. Since Task 5 already created the account, this checks the sign-in path.
  5. Answer any Needs-answer questions once.
  6. Confirm Applied in the Tracker and in Workday's "My Applications".

  Record the results in the ledger.
