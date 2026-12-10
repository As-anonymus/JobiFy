# Apify Job Sources Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** add three job sources, read through Apify's HTTP API, to the existing scan pipeline, inside a hard monthly budget:
- LinkedIn jobs;
- company careers sites;
- LinkedIn hiring posts.

**Architecture:** One small Apify client handles the HTTP calls, the budget check and usage recording. Three thin source adapters implement the existing `PortalAdapter` protocol (`discover`, `fetch_details`) and map actor output to `JobPosting`. The existing `run_scan`, `select_new_matches` and `store_match` handle matching, dedupe and storage. Changes there are small: a `details_inline` flag, routing posts to normal scoring, Workday company upserts, and labels. Every new-source job carries an `external_url`, so the existing apply guards keep it off the apply queue unless it is a Workday job.

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy, httpx (`MockTransport` in tests), pytest; React + vitest.

**Spec:** `docs/superpowers/specs/2026-12-10-apify-job-sources-design.md`. Read the whole spec, including "Builder-check answers"; those answers are binding.

## Global Constraints
- **Portal names:** `linkedin`, `careers`, `linkedin_posts`. They go in `SOURCE_PORTALS = ("linkedin", "careers", "linkedin_posts")` in `models.py`, never in `PORTALS`.
- **Token handling:**
  - Keychain name `apify_token`, read with `config.get_secret` and written with `config.set_secret`.
  - Sent only as the header `Authorization: Bearer <token>`.
  - Never in a URL, log line, exception message, API response, fixture or commit.
- **Endpoints:**
  - Runs: `POST https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items`, where `{actor}` is `user~name`. httpx timeout 300 s.
  - Usage: `GET https://api.apify.com/v2/users/me/limits`. Read the month's usage from `data.current.monthlyUsageUsd`.
- **Budget:**
  - Overall cap: `AppSettings.apify_cap_usd`, default `4.50`.
  - Sub-budgets: linkedin `0.50`, careers `2.00`, linkedin_posts `2.00`.
  - Skip reason text, exactly: `Monthly Apify budget reached`.
- **Run sizes and intervals:**
  - linkedin: `maxJobs` 50, every 6 h.
  - careers: `maxItems` 40, every 24 h.
  - linkedin_posts: 20 posts, every 24 h.
- **Prices per item** (config, to be confirmed in Task 6): linkedin `0.00001`, careers `0.001`, linkedin_posts `0.0015`.
- **Health on a bad token:**
  - `needs_token`, with the message `Apify token missing or invalid`.
  - With no token, no network call is made.
- **Labels:**
  - `portal_label`: `LinkedIn`, `Company careers`, `LinkedIn post`. Add ` → Workday` when `external_kind == "workday"`.
  - `found_via` keys: `linkedin`, `careers`, `linkedin_post`. Labels: `LinkedIn`, `Company careers`, `LinkedIn post`.
- **LinkedIn account and email:**
  - The app never logs into, messages, or Easy-Applies on LinkedIn.
  - Recruiter emails go through `mailto:` only.
- **Fixtures** live in `tests/fixtures/apify/`, with scrubbed values: example.com emails, `ACME`-style companies, fake ids. The first JSON key is `"_note": "hand-written from the published schema; unverified"` until Task 6 replaces it.
- **Owner-only API:** every new route sits under a router that has `Depends(require_owner)`.
- **Commits:** explicit paths only. Each commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push.

## Review Focus
1. A LinkedIn or careers job **without a Workday link** must never be queued, whether automatically or by tapping Apply. The owner would expect "Company site" / "Open on LinkedIn", never a stuck "queued". Tests: Task 4, `test_store_match_never_queues_source_job_without_workday`; Task 4, `test_apply_refuses_portal_without_adapter`.
2. **The usage endpoint fails or times out.** The run must be skipped (fail closed), not run blind. Test: Task 1, `test_budget_fails_closed_when_usage_unreadable`.
3. **An actor returns an error row, an empty list, or items with missing fields.** The LinkedIn actor returns an error row for empty searches. The result must be zero postings or skipped items, never a crash or a half-filled job. Test: Task 2, `test_error_row_and_partial_items_are_skipped`.
4. **No token yet.** The scan makes no HTTP call, and the source shows `needs_token` on Home. Test: Task 4, `test_source_without_token_needs_token_no_http`.
5. **Posts that aren't job openings or are too old** are dropped, never shown in Review:
   - a job seeker's post (`#opentowork`, "I am looking for");
   - a post older than `posted_within_days`.

   Test: Task 3, `test_classifier_drops_seekers_and_old_posts`.

---

### Task 1: Apify client and budget

**Files:**
- Create: `backend/jobapp/apify.py`
- Modify: `backend/jobapp/models.py`
  - `AppSettings.apify_cap_usd: float = 4.50`
  - new table `ApifyUsage(month: str "YYYY-MM", source: str, items: int, usd: float)`, primary key `(month, source)`
  - `SOURCE_PORTALS`
  - `init_db` seeds a `PortalState` for each `SOURCE_PORTALS` entry
- Test: `tests/test_apify.py`

**Interfaces:**
- Produces:
  - `ActorSpec(actor: str, usd_per_item: float, sub_budget_usd: float, max_items: int, interval: timedelta)`: a frozen dataclass.
  - `ACTORS: dict[str, ActorSpec]`, keyed by source portal name. The posts actor id defaults to `harvestapi~linkedin-post-search`.
  - `class ApifyAuthError(Exception)`, `class ApifyCreditError(Exception)`, `class ApifyError(Exception)`, `class BudgetSkip(Exception)`. The message of `BudgetSkip` is the skip reason.
  - `class ApifyClient`:
    - `__init__(self, http: httpx.AsyncClient, token_getter: Callable[[], str])`
    - `async run_actor(actor: str, input: dict) -> list[dict]`
    - `async monthly_usage_usd() -> float`
  - `def check_budget(session, source: str, spec: ActorSpec, apify_usage_usd: float, now: datetime) -> None`: raises `BudgetSkip("Monthly Apify budget reached")`.
  - `def record_usage(session, source: str, items: int, spec: ActorSpec, now: datetime) -> None`
  - `def has_token() -> bool`, which wraps `config.has_secret("apify_token")`.
  - `async def usage_or_skip(client: ApifyClient) -> float`: returns `monthly_usage_usd()`. On any `ApifyError`, `ApifyAuthError` excepted, or `httpx.TimeoutException`, it raises `BudgetSkip("Couldn't read Apify usage")`.

Steps:
- [ ] **Step 1: Write the failing tests** with an `httpx.MockTransport`:
  - `test_run_actor_posts_input_with_bearer_header`. Assert:
    - the method is POST;
    - the URL path is `/v2/acts/johnvc~linkedin-jobs-api/run-sync-get-dataset-items`;
    - the `Authorization` header is `Bearer tok`;
    - `"tok" not in str(request.url)`;
    - the JSON body equals the input.
  - `test_run_actor_maps_errors`: 401 and 403 raise `ApifyAuthError`; 402 raises `ApifyCreditError`; 500 raises `ApifyError`. For each case, `"tok" not in str(exc)`.
  - `test_monthly_usage_reads_current_usage`: the body `{"data":{"current":{"monthlyUsageUsd":1.23}}}` gives `1.23`.
  - `test_budget_skips_when_sub_budget_exceeded`: `ApifyUsage` holds careers `usd=1.99`. Then `check_budget(..., "careers", ACTORS["careers"], 0.0, now)` raises `BudgetSkip`, because 40 × 0.001 would pass 2.00.
  - `test_budget_skips_when_overall_cap_exceeded`: `apify_usage_usd=4.49` raises.
  - `test_budget_allows_within_limits`.
  - `test_budget_fails_closed_when_usage_unreadable`. Define a helper `async def usage_or_skip(client) -> float` that raises `BudgetSkip("Couldn't read Apify usage")` on any `ApifyError` or timeout. The test asserts that it raises.
  - `test_record_usage_accumulates_per_month_and_source`: two records add up; a new month starts at 0.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_apify.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement `apify.py` and the model changes. Add the `ApifyUsage` table and the `apify_cap_usd` column through `migrate.py`'s automatic column add. Months are UTC `YYYY-MM`.
- [ ] **Step 4:** Run the tests above plus `tests/test_migrate.py` and `tests/test_models.py`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sources): Apify client, budget and usage`.

### Task 2: LinkedIn jobs and company careers adapters

**Files:**
- Create:
  - `backend/jobapp/portals/apify_sources/__init__.py`
  - `backend/jobapp/portals/apify_sources/base.py` (the shared `ApifySource`)
  - `backend/jobapp/portals/apify_sources/linkedin.py`
  - `backend/jobapp/portals/apify_sources/careers.py`
  - `tests/fixtures/apify/linkedin_jobs.json`
  - `tests/fixtures/apify/careers_jobs.json`
- Test: `tests/portals/apify_sources/test_jobs.py`

**Interfaces:**
- Consumes from Task 1: `ApifyClient`, `ACTORS`, `check_budget`, `record_usage`, `usage_or_skip`, `has_token`, `BudgetSkip`, `ApifyAuthError`.
- Produces:
  - `class ApifySource` (base), with:
    - `name: str` and `details_inline = True`;
    - `__init__(self, name: str, client: ApifyClient, session_factory, clock=now_utc)`;
    - `async discover(profile: ProfileSpec) -> list[JobPosting]`;
    - `async fetch_details(posting) -> JobDetail`, which returns `JobDetail(description=posting.description, external_url=<the posting's apply url>)` with no network call;
    - abstract `build_input(profile, turn: int) -> dict` and `to_postings(items: list[dict]) -> list[JobPosting]`.
  - `discover`, in order:
    1. raise `ApifyAuthError` when there is no token;
    2. read usage with `usage_or_skip`;
    3. call `check_budget`;
    4. call `run_actor`;
    5. call `record_usage(len(items))`;
    6. return `to_postings(items)`.

    The rotation `turn` is an in-memory counter per profile id, so it resets on restart.
  - `LinkedInJobsSource` and `CareersSource`.
- **Mapping rule, which applies to both sources.** Every posting gets an `external_url`:
  - the item's apply URL when present and not empty;
  - otherwise the posting's own page URL (the LinkedIn job page or the careers page).

  This keeps `external_kind` from ever being `None` for these portals. `found_via` is the portal's key (`linkedin` / `careers`).

Steps:
- [ ] **Step 1:** Write the fixtures, hand-written from the published output schemas, with values scrubbed:
  - **LinkedIn fields:** `jobId`, `jobUrl`, `title`, `companyName`, `location`, `description`, `employmentType`, `salary`, `postedDate`, `applyType`, `applyUrl`.
  - **LinkedIn rows to include:**
    - one Workday `applyUrl` (`https://acme.wd5.myworkdayjobs.com/en-US/External/job/X_R1`);
    - one other company `applyUrl`;
    - one `applyType: "linkedin"` row with no `applyUrl`;
    - one error row `{"result_type":"error", ...}`;
    - one item missing `title`.
  - **Careers fields:** `id`, `title`, `company`, `applyUrl`, `location`, `postedAt`, `description`, `salaryText`, `workMode`, `employmentType`, `ats`.
  - **Careers rows to include:** one Workday row and one Greenhouse row.
- [ ] **Step 2: Write the failing tests**:
  - `test_linkedin_maps_items_to_postings`. Assert:
    - portal `linkedin`, `found_via` `linkedin`;
    - the Workday row's `external_url` is its `applyUrl`;
    - the `applyType: linkedin` row's `external_url` is its `jobUrl`;
    - `posted_at` is parsed.
  - `test_error_row_and_partial_items_are_skipped`: the error row and the title-less item produce no postings, and nothing raises.
  - `test_linkedin_input_rotates_keywords_and_locations`. A profile has keywords `["a","b"]` and locations `["X","Y"]`. Turn 0 uses `keyword "a"` and `location "X"`; turn 1 uses `"b"` and `"Y"`. `maxJobs` is 50. `timeRange` is the past-week value when `posted_within_days=3` and the past-24h value when it is 1. Use the enum strings from the actor's OpenAPI spec. If they can't be read, use `"past-week"` / `"past-24h"` and note it in the report.
  - `test_careers_input`: `countries == ["India"]`, `city` equals the profile locations, `postedWithinDays` equals the profile value, `includeDescription is True`, `maxItems == 40`, and `keywords` is the comma-joined profile keywords.
  - `test_careers_maps_items`.
  - `test_discover_records_usage_and_respects_budget`: a budget skip raises `BudgetSkip` and makes no run call; a successful run records `items=len(items)`.
  - `test_fetch_details_no_network`.
- [ ] **Step 3:** Run the new test file. Expected: FAIL.
- [ ] **Step 4:** Implement.
- [ ] **Step 5:** Run the new test file. Expected: PASS.
- [ ] **Step 6:** Commit `feat(sources): LinkedIn jobs and company careers adapters`.

### Task 3: LinkedIn hiring-posts adapter

**Files:**
- Create:
  - `backend/jobapp/portals/apify_sources/posts.py`
  - `tests/fixtures/apify/linkedin_posts.json`
- Test: `tests/portals/apify_sources/test_posts.py`

**Interfaces:**
- Consumes `ApifySource` from Task 2.
- Produces:
  - `LinkedInPostsSource`.
  - `def classify_post(text: str) -> bool`: True for a hiring post.
  - `def extract_post(item: dict, now: datetime, max_age_days: int) -> JobPosting | None`.
- **Posting fields:**
  - portal `linkedin_posts`, `portal_job_id` = the post id or URL, `found_via` `linkedin_post`;
  - `title` = the extracted role, at most 80 characters;
  - `company` = the author's company, or `""`;
  - `description` = the post text; `url` = the post URL.
- **Every post carries an `invite=InviteInfo(source="linkedin_post", message=<text up to 2000 chars>, mail_id=None)`.** Its kind, by what the post contains:
  - an email address gives `kind "mail"`, with `reply_to` = the first email address;
  - a Workday link gives `kind "direct"`, `form_url=None`, and `external_url` = that link;
  - any other link gives `kind "form"`, with `form_url` = that link;
  - neither gives `kind "form"`, with `form_url` = the post URL.

  `external_url` is always set: the Workday link, the other link, or the post URL.
- **Input:** `searchQueries`, or the actor's keyword field, built from `"<keyword> hiring"`. Rotate by turn. Sort by newest, set the posted window to the past day, and ask for 20 posts. Field names come from the actor's schema; record the chosen names in the report.

Steps:
- [ ] **Step 1:** Write the fixture with these posts:
  - a hiring post with an email address;
  - a hiring post with a Workday link;
  - a hiring post with a Google Forms link;
  - a "DM me" hiring post;
  - an `#opentowork` seeker post;
  - an "I am looking for a new role" post;
  - a hiring post dated 10 days ago;
  - a post with no text.
- [ ] **Step 2: Write the failing tests**:
  - `test_classifier_drops_seekers_and_old_posts`. With `max_age_days=3`:
    - the seeker posts give `None`;
    - the 10-day-old post gives `None`;
    - the empty post gives `None`.
  - `test_post_with_email_is_mail_invite`: the invite has `kind "mail"`, `reply_to` is the email, and `source` is `"linkedin_post"`.
  - `test_post_with_workday_link_is_direct`: `kind "direct"`, and `external_url` is the Workday link.
  - `test_post_with_form_link_is_form` and `test_dm_post_points_to_post_url`.
  - `test_role_extraction`: `"We're hiring a Senior Data Engineer in Pune"` gives a title containing `"Senior Data Engineer"`.
- [ ] **Step 3:** Run the new test file. Expected: FAIL.
- [ ] **Step 4:** Implement it. The classifier is rule-based: hiring signals and seeker signals, as listed in the spec. Role extraction takes a title-like phrase after `hiring|looking for|opening for|vacancy for`, else the first line.
- [ ] **Step 5:** Run the new test file. Expected: PASS.
- [ ] **Step 6:** Commit `feat(sources): LinkedIn hiring posts adapter`.

### Task 4: Pipeline integration (scanner, ingest, apply guards, labels, wiring)

**Files:**
- Modify:
  - `backend/jobapp/scanner.py`
  - `backend/jobapp/ingest.py`
  - `backend/jobapp/portals/base.py` (`portal_label`, `FOUND_VIA_LABELS`)
  - `backend/jobapp/api/applications.py` (`apply`)
  - `backend/jobapp/main.py`
- Test: `tests/test_scanner.py`, `tests/test_ingest.py`, `tests/api/test_applications.py`

**Interfaces:**
- Consumes the adapters from Tasks 2–3 and the exceptions from Task 1.
- Produces:
  - **`run_scan`:**
    - When `getattr(adapter, "details_inline", False)` is set, there is no `MAX_DETAILS_PER_SCAN` cap and no detail or profile delays.
    - `BudgetSkip` sets `last_stats={"skipped": <reason>}` and leaves `health` unchanged.
    - `ApifyAuthError` sets health `needs_token` with `last_error "Apify token missing or invalid"`.
    - `ApifyCreditError` sets `health "error"` and the message `Apify credit used up — sources paused until next month`. It also sets `next_scan_at` to 00:00 UTC on the 1st of next month.
  - **`ScanScheduler`:**
    - For `portal in SOURCE_PORTALS`, `_reschedule` uses `ACTORS[portal].interval`. Active hours come from the `naukri` `PortalSettings`; a run that falls outside them moves to the next window start.
    - The apply-queue kick runs after the scan, only for `workday`.
  - **`select_new_matches`:**
    - A posting whose `invite.source == "linkedin_post"` takes the normal `evaluate()` path, not `evaluate_hard_rules`, and is not passed to `absorb_invite`.
    - `evaluate` must enforce `posted_within_days` on it.
  - **Ingest:**
    - Workday URLs from these portals upsert `WorkdayCompany` with `source=<portal>`.
    - `store_match` queues a job only when `apply_portal(job)` has an apply adapter, which means `naukri` native or `workday`.
  - **`apply` endpoint:** returns 409 `"Apply on company site"` when `apply_portal(job) not in ("naukri", "workday")`.
  - **`main.py`:** registers the three sources in the scheduler's adapter dict. They are not given to the `ApplyQueue`. They share one `httpx.AsyncClient`, with TLS verification on (`tls.py`).

Steps:
- [ ] **Step 1: Write the failing tests**:
  - `test_source_without_token_needs_token_no_http`:
    - `run_scan` with a `LinkedInJobsSource` and a transport that fails on any request;
    - `has_token` monkeypatched to False;
    - assert health is `needs_token`, the message is exact, and no request was made.
  - `test_inline_source_stores_all_matches`: 30 matching postings are all stored, past the 12-detail cap, and the delay callables are never awaited.
  - `test_budget_skip_recorded_not_error`.
  - `test_credit_error_pauses_until_next_month`.
  - `test_store_match_never_queues_source_job_without_workday`. The profile has `auto_apply=True`. A `linkedin` job whose `external_url` is a LinkedIn page, and a `careers` Greenhouse job, both stay `matched`. A `careers` Workday job with `handoff_auto_apply=True` is `queued`.
  - `test_apply_refuses_portal_without_adapter`: a `linkedin` job with `external_kind None` (forced in the DB) gets 409.
  - `test_linkedin_post_uses_normal_scoring`: a post with no profile keywords is filtered, and a keyword-matching post scores below 100.
  - `test_source_workday_url_upserts_company`.
  - `test_source_reschedule_uses_fixed_interval`: `linkedin` gets about 6 h, `careers` about 24 h.
  - `test_portal_and_found_via_labels`: `LinkedIn`, `Company careers → Workday`, `LinkedIn post`.
- [ ] **Step 2:** Run the new tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `.venv/bin/pytest -q` and `.venv/bin/pytest -q -m browser`. Expected: all pass (baselines: 911 and 98, plus the new tests).
- [ ] **Step 5:** Commit `feat(sources): scan, ingest and apply-guard integration`.

### Task 5: Connections API and UI

**Files:**
- Modify:
  - `backend/jobapp/api/connections.py`
  - `backend/jobapp/api/settings.py` (scan-now must accept `SOURCE_PORTALS`)
  - `backend/jobapp/api/home.py` (the worker portals list includes the sources)
  - `frontend/src/screens/ProfileHub.tsx` (`ConnectionsCard`)
  - `frontend/src/api/types.ts`
  - `frontend/src/screens/Home.tsx` (Needs you shows `needs_token`)
  - `frontend/src/screens/JobDetails.tsx`, `frontend/src/screens/Review.tsx` (button label)
- Test: `tests/api/test_connections.py`, `frontend/src/screens/ProfileHub.test.tsx`, `Home.test.tsx`, `Review.test.tsx`

**Interfaces:**
- **`GET /api/connections`** adds:
  ```
  apify: {connected: bool, cap_usd: float, used_usd: float,
          sources: [{portal, label, used_usd, sub_budget_usd, health, last_error, last_scan_at, next_scan_at}]}
  ```
  `used_usd` is this month's sum from `ApifyUsage`.
- **`PUT /api/connections/apify`** with body `{token: str}`:
  - validates non-empty, at most 200 characters;
  - calls `set_secret("apify_token", token)`;
  - resets the health of each source from `needs_token` to `ok`;
  - returns 204 with no body;
  - never echoes the token.
- **`DELETE /api/connections/apify`** removes the secret.
- **`PUT /api/connections/apify/cap`** with body `{cap_usd: float}`, between 0 and 5.00.
- **Buttons:**
  - The "Company site" button reads **"Open on LinkedIn"** when the URL host is `linkedin.com` or `*.linkedin.com`.
  - A post's mail invite uses the existing `mailto:` button. Prefill the subject `Application: <title>` and the body from the profile `email_template` when present.

Steps:
- [ ] **Step 1: Write the failing tests:**
  - **API:**
    - `test_connections_reports_apify`;
    - `test_put_token_stores_secret_and_never_returns_it`: the response body is empty, and `"tok" not in` the response or the logs captured with `caplog`;
    - `test_token_rejected_when_empty`;
    - `test_cap_bounds`;
    - `test_routes_owner_only`: 401 or 403 without a session.
  - **Vitest:**
    - the Apify row shows "Not connected" and a token field;
    - after saving, it shows "$1.23 of $4.50 this month" and a row per source with Scan now;
    - Home's Needs you lists "LinkedIn — Apify token missing or invalid";
    - Review and JobDetails show "Open on LinkedIn" for a linkedin.com `external_url`;
    - a `linkedin_post` mail invite's mailto `href` includes the encoded subject.
- [ ] **Step 2:** Run the new tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The token input is `type="password"` and `autoComplete="off"`, and it clears after saving.
- [ ] **Step 4:** Run:
  - the full pytest suite;
  - vitest (`cd frontend && PATH=$HOME/.local/node/bin:$PATH npx vitest run`, baseline 244);
  - the build (`PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`).

  Expected: all pass.
- [ ] **Step 5:** Commit `feat(sources): Apify connection, usage and source labels in the app`.

### Task 6: Live check with the owner's token (controller-run, needs the owner)

This is not a subagent task. It needs the owner's Apify account.
- [ ] The owner creates a free Apify account and pastes the token in Profile › Connections.
- [ ] Run each actor once with small inputs: LinkedIn 5 jobs, careers 5, posts 10. For posts, also run 10 posts through the alternative `aolmo~linkedin-post-search`, then pick the one that returns full text, URL and date at the lower cost. Update `ACTORS` if the choice changes.
- [ ] Save one real response per actor, scrubbed: names become `Person N`, companies become `ACME N`, emails become `@example.com`, ids become fake. These replace the hand-written fixtures, without the `_note` key.
- [ ] Fix any field names or enum values that differ, and update the tests.
- [ ] Confirm the per-item prices from the Apify run cost (`usageTotalUsd` / items) and update `ACTORS`.
- [ ] Leak-grep the fixtures for the owner's name, email, phone, token, and real ids.
- [ ] Run the full suites, then commit `test(sources): fixtures from live runs; confirmed prices and fields`.
- [ ] Deploy: build, restart through launchctl. Then let one scan of each source run, and check that jobs appear in Review with their labels.
