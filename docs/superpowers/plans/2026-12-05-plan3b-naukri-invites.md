# Plan 3b: Naukri invites, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to carry out this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each Naukri scan also reads the owner's recruiter invites (NVites and Pro invites). Invites that pass the profile's hard rules become applications with an "Invite" label:
- Direct and question invites go through the existing apply flow.
- Google-Form and reply-by-email invites go to Review for the owner.

**Architecture:**
- Add an optional adapter method, `discover_invites()`. `run_scan` calls it once per scan, after the per-profile searches.
- Invite postings are matched by a hard-rules-only evaluator and stored through the existing `store_match`, plus invite fields on `Job`.
- Form and mail invites are never queued.
- The phone shows the label and two Review states, each with **Mark applied**.

**Tech stack:** the existing FastAPI, SQLAlchemy/SQLite with `migrate.ensure_columns`, Playwright in the Naukri Chrome profile, and React/Vite.

**Spec:** `docs/superpowers/specs/2026-12-05-naukri-invites-design.md` (owner-approved), which extends `docs/superpowers/specs/2026-12-04-job-app-design.md`.

## Global Constraints

- Invites are filtered by hard rules only: block words, skip companies, locations, and min CTC, where "Not disclosed" passes. The keyword score and "posted within N days" are skipped.
- Google Forms are never auto-filled. A reply-by-email invite never sends anything in this plan; "Send details" comes with the mailer.
- No AI for reading or writing invite replies.
- No stealth and no header spoofing. A login wall raises `PortalNeedsLogin`, exactly like search.
- Invite reads happen inside the Naukri scan, so they share its portal lock, pacing, active hours and Pause. There is no new scheduler.
- One application per job. An invite for a job already stored never creates a second application. A stored, not-yet-applied job gets the invite fields added.
- Fixtures are scrubbed of the owner's personal data and of recruiter names, emails and phone numbers before commit.
- Never change the owner's Naukri profile or resume. Never delete or recreate `data/jobapp.db`. Local branch only.

## Review Focus

1. **An invite for a job already in Review from a search.** No new application. The existing one gains the invite fields and the "Invite" label. (Task 3 test `test_invite_for_stored_job_marks_existing`.)
2. **An invite whose company is on the skip list, or whose title has a block word.** It is filtered, never stored. (Task 3 test `test_invite_hard_rules_still_apply`.)
3. **A form or mail invite while auto-apply is on.** It is never queued, and goes to Review in its own state. (Task 3 test `test_form_and_mail_invites_never_queued`.)
4. **The invites endpoint returns a login wall or an error while search succeeded.** A login wall is handled like search (`needs_login`). Any other invites failure is logged in the scan stats as `invites_error` and does not discard the search results. (Task 3 test `test_invites_failure_keeps_search_results`.)
5. **An invite with neither a Google-Form link nor an email request, but with a questionnaire.** Its kind is `direct`, and it goes through the normal apply flow. (Task 2 test `test_kind_classification`.)

---

### Task 1: Passive invites probe, fixtures and notes (controller and owner)

**Files:**
- Create: `backend/jobapp/portals/naukri/invites_probe.py`, `tests/portals/naukri/test_invites_probe.py`, `tests/fixtures/naukri/invites/` (scrubbed JSON plus `README.md`), `docs/naukri-invites-notes.md`

**Interfaces:**
- `wanted(url: str) -> bool` is true for Naukri JSON URLs containing `invite`, `nvite`, `recommend` or `inbox`.
- `python -m jobapp.portals.naukri.invites_probe [--out DIR]` opens the owner's invites page in `BrowserManager(data_dir(), headless=False).context("naukri")` and saves wanted JSON responses plus one DOM snapshot.
  - Start page: `https://www.naukri.com/mnjuser/inbox`. The probe prints the final URL. If Naukri moved invites, the controller passes `--url`.
  - It waits 60 s. It never clicks, types or opens an invite. Exit 2 means the profile is in use, the same as the Naukri apply recorder.

- [ ] **Step 1:** Write the failing test `test_wanted_filters_urls`. Implement, then commit with `feat(naukri): passive invites probe`.
- [ ] **Step 2: Live run (needs the owner).** The server holds the Naukri Chrome profile, so the owner stops it: `launchctl unload ~/Library/LaunchAgents/com.jobapp.server.plist`. The controller runs the probe, and the owner may scroll the page or open the NVites/Pro-invites tabs in that window if they aren't loaded. Then the owner restarts the server with `launchctl load …`.
- [ ] **Step 3:** Write `docs/naukri-invites-notes.md`, covering:
  - the endpoint(s)
  - each invite's fields: job id, title, company, location, CTC, recruiter, message text, any links, invite type such as NVite or Pro, and read or unread
  - how a Google-Form link and an "email these details" request appear
  - how the invite's job relates to the search `jobId`, which matters for dedupe
  - anything unobserved, marked as such

  Save one or two scrubbed responses to `tests/fixtures/naukri/invites/`, with names, emails and phones replaced by `<...>`.
- [ ] **Step 4:** Run a leak grep for the owner's name, email and phone, and for any `@` that isn't a placeholder. No hits allowed. Commit with `test(naukri): invites fixtures and notes`.

### Task 2: Invite parsing and model fields

**Files:**
- Create: `backend/jobapp/portals/naukri/invites.py`
- Modify: `backend/jobapp/portals/base.py`, `backend/jobapp/models.py`, `backend/jobapp/migrate.py` (`ensure_columns` for the new `jobs` columns)
- Test: `tests/portals/naukri/test_invites.py`, `tests/test_migrate.py`

**Interfaces:**
- `JobPosting` gains `invite: InviteInfo | None = None`.
- `InviteInfo` is a frozen dataclass:
  - `kind: Literal["direct", "form", "mail"]`
  - `source: str`, for example "nvite" or "pro"
  - `form_url: str | None`
  - `message: str`, the recruiter's text with tags stripped
  - `reply_to: str | None`
- `Job` gains `invite_kind: str | None`, `invite_source: str | None`, `invite_form_url: str | None`, `invite_message: str = ""` and `invite_reply_to: str | None`. All are nullable and added by `ensure_columns`, so the live DB gains them without data loss.
- `parse_invites(body: dict, now: datetime) -> list[JobPosting]`, using the field names from Task 1's notes. `portal="naukri"`, and `portal_job_id` is the same id the search uses for that job, so dedupe works.
- `classify(message: str, links: list[str]) -> tuple[kind, form_url, reply_to]`:
  - `form` when any link host is `docs.google.com` with a path starting `/forms`, or the host is `forms.gle`.
  - Otherwise `mail` when the message asks to email or share details (`(send|share|mail|email)\b.{0,40}\b(details|resume|cv|following)` case-insensitive, or "revert with") and contains an email address. `reply_to` is that address.
  - Otherwise `direct`.

- [ ] **Step 1: Write the failing tests:**
  - `test_parse_invites_fixture_fields`
  - `test_kind_classification` (Review Focus 5). Cover a forms.gle link, a docs.google.com/forms link, a "please share the following details to hr@x.com" message, a plain invite with a questionnaire, and a message with an email but no request, which is `direct`.
  - `test_migrate_adds_invite_columns_keeps_rows`
- [ ] **Step 2:** Run, implement, and run the full suite.
- [ ] **Step 3:** Commit with `feat(naukri): parse and classify invites`.

### Task 3: Scan, match and store invites

**Files:**
- Modify:
  - `backend/jobapp/matching.py`, adding `evaluate_hard_rules`
  - `backend/jobapp/ingest.py`, handling invites in `select_new_matches` and `store_match`
  - `backend/jobapp/scanner.py`, calling `discover_invites` once per scan
  - `backend/jobapp/portals/naukri/adapter.py`, adding `discover_invites`
- Test: `tests/test_matching.py`, `tests/test_ingest.py`, `tests/test_scanner.py`, `tests/portals/naukri/test_adapter_invites.py`

**Interfaces:**
- `evaluate_hard_rules(posting, profile) -> MatchResult | None` applies block words, skip companies, location (with the existing `_location_ok`) and min CTC only. It returns `MatchResult(score=100, matched_keywords=())`.
- `NaukriAdapter.discover_invites() -> list[JobPosting]` loads the endpoint from Task 1 through the existing `_capture_json`. A login wall raises `PortalNeedsLogin`.
- `run_scan`:
  - After the profile searches, if the adapter `hasattr(adapter, "discover_invites")`, it awaits `profile_delay()`, then calls it.
  - `PortalNeedsLogin` propagates as today.
  - Any other exception becomes `stats["invites_error"] = str(e)` and the scan continues.
  - Invite postings are passed to `select_new_matches`, which uses `evaluate_hard_rules` for postings whose `invite` is set and picks the lowest-id profile that passes.
- Duplicates: when an invite posting matches an existing stored job by `(portal, portal_job_id)` or dedupe key, and that job's application isn't `applied`, set the job's invite fields, add an `ApplicationEvent("invited")`, and count it as `stats["invites_marked"]`. Never add a second application.
- `store_match` copies the invite fields. For `kind in ("form", "mail")` the application is never queued and stays in Review (`matched`), whatever auto-apply is set to. `direct` follows the existing rule.
- `MAX_DETAILS_PER_SCAN` applies to search candidates and invite candidates combined. Invites are ordered first, so they're never starved by search results.

- [ ] **Step 1: Write the failing tests:**
  - `test_evaluate_hard_rules_skips_keywords_and_recency`
  - `test_invite_hard_rules_still_apply` (Review Focus 2)
  - `test_invite_for_stored_job_marks_existing` (Review Focus 1)
  - `test_form_and_mail_invites_never_queued` (Review Focus 3)
  - `test_direct_invite_queued_when_auto_apply_on`
  - `test_invites_failure_keeps_search_results` (Review Focus 4)
  - `test_invites_login_wall_sets_needs_login`
  - `test_invites_first_within_detail_cap`
- [ ] **Step 2:** Run, implement, and run the full suite.
- [ ] **Step 3:** Commit with `feat(naukri): scan invites with hard-rules matching`.

### Task 4: Phone UI for invites, then the live check

**Files:**
- Modify:
  - `backend/jobapp/api/schemas.py` and `backend/jobapp/api/applications.py`, exposing `invite: {kind, source, form_url, message, reply_to} | null` on cards and detail
  - `frontend/src/api/types.ts`, `frontend/src/components/JobCard.tsx`, `frontend/src/screens/Review.tsx`, `frontend/src/screens/ApplicationDetail.tsx`
- Test: `tests/api/test_applications.py`, `frontend/src/components/JobCard.test.tsx`, `frontend/src/screens/Review.test.tsx`

**Interfaces:**
- Card chip text is "Invite" for any invite.
- In Review:
  - **Invite – fill form**: an **Open form** button (opens `form_url` in a new tab) and **Mark applied**.
  - **Invite – reply by email**: the recruiter's message (first 4 lines, expandable), `reply_to` as a `mailto:` link, and **Mark applied**.
  - A **direct** invite shows the normal Apply, Skip and Save buttons.
- **Mark applied** uses the existing `POST /api/applications/{id}/mark-applied`. No new route.
- Styling uses the existing `theme.css` tokens.

- [ ] **Step 1: Write the failing tests:**
  - `test_invite_fields_in_card_and_detail` (API)
  - `shows Invite chip`
  - `form invite shows Open form and Mark applied, no Apply`
  - `mail invite shows message and mailto`
- [ ] **Step 2:** Implement. Run the backend and frontend suites and `npm run build`. Commit with `feat(frontend): invite label and Review states`.
- [ ] **Step 3: Live check with the owner.**
  1. Restart the server.
  2. Wait for a Naukri scan. Invites that pass the hard rules appear with "Invite".
  3. A direct invite applies through the normal flow when the owner taps Apply, or when auto-apply is on.
  4. A form or mail invite shows its state.

  Record the results in the ledger.
