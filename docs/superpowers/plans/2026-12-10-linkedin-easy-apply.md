# LinkedIn Easy Apply Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** LinkedIn jobs found by the Apify `linkedin` source are auto-applied through LinkedIn Easy Apply in the app's own logged-in Chrome profile. Questions the app can't answer go to the existing Needs-answer flow.

**Design.** The owner approved this on 2026-12-10, accepting the account-restriction risk. Because of the token budget, the design lives in this plan instead of a separate spec.
- **Apply portal.** `linkedin` becomes an apply portal alongside naukri and workday, with its own `PortalSettings`. Seeded defaults:
  - `daily_apply_cap=10`;
  - `gap_min_seconds=300`, `gap_max_seconds=900`;
  - the same active hours as the other portals.

  It shows on the Pacing screen. Discovery stays on the Apify schedule.
- **Session.** The owner signs in once through `python -m jobapp.portals.linkedin.login`, which stores the `li_at` cookie in the `linkedin` browser profile; this is already built (3ca88d6). The app never stores the LinkedIn password.
- **Apply flow.** The adapter opens the job page.
  - **Easy Apply.** Step through the `<dialog>`:
    - contact info is prefilled, so keep it;
    - resume: select our resume if it is listed, otherwise upload `settings.resume_path` byte for byte;
    - additional questions: answer from the answer bank;
    - review: click "Submit application" and confirm it was sent.
  - **Unanswerable required questions:** return `needs_answer` with the questions. The owner answers them on the phone and the job is re-queued, exactly as with Workday.
  - **No Easy Apply:** read the external Apply link and return it on the result. A Workday link is handed to the Workday queue; any other link turns the job into a company-site job (`matched`, "Company site").
  - **Challenges:** any CAPTCHA, "unusual activity" or verification page, or a URL containing `/checkpoint/`, `/authwall` or `/login`, raises `PortalNeedsLogin`. That pauses LinkedIn applying, with health `needs_login`, and puts the job back, as Naukri does. Never solve or bypass a challenge.
- **No stealth.** No fingerprint or user-agent changes. Pacing comes only from the caps and gaps above.

**Recorded pages.** In `/private/tmp/claude-131784138/s/051387174074/scratchpad/li/probe/`:
- `<jobid>_s<N>.html`: the dialog `outerHTML` per step;
- `.png`: screenshots;
- `job0.html`: a full job page with the button `aria-label="Easy Apply to this job"`.

Three jobs were recorded:
- `4498716082`: contact, resume, questions, then the review page with Submit.
- `4498758194` and `4500665604`: blocked at a required question, which is a text field ("How many years of work experience do you have with Data Engineering?").

The modal is a `<dialog>` element. Step buttons are "Next", "Review" and "Submit application", plus "Back". Class names are obfuscated, so select only by role, aria-label, label text and input type.

**These recordings contain the owner's personal data** (name, email, phone, photo URLs). Fixtures made from them MUST be scrubbed: Person Example, `person@example.com`, `+91 9000000000`, no image URLs. Leak-grep the fixtures for the owner's name, email and phone before committing.

## Global Constraints
- **Portal name:** `linkedin`.
- **Seeded `PortalSettings`:** cap 10, gaps 300–900 s.
- **Health on a challenge:** `needs_login`, message `LinkedIn needs you to sign in or verify — open the app's LinkedIn window`.
- **Never click "Submit application"** in a test that uses a real network. Browser tests use `page.set_content` with fixtures only, following `tests/portals/workday/test_form_browser.py`.
- **Resume:** the resume is uploaded byte-for-byte from `settings.resume_path`. No cover letter.
- **Answer bank:** use `AnswerBank.resolve(Question)` from `backend/jobapp/answers.py`. A required field with no resolved answer becomes a `Question` in `needs_answer`. Consent-style checkboxes follow the existing R17 rule: only an exact per-company answer.
- **Commits:** explicit paths (`git commit -- <paths>`). Every message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push.

## Review Focus
1. A job page that shows a checkpoint or authwall raises `PortalNeedsLogin`. It must never be filled in or marked `failed` in a loop. (Task 2 test.)
2. A required question left unanswered never gets submitted. The result is `needs_answer` and the dialog is discarded. (Task 2 test.)
3. A non–Easy Apply job is never marked `applied`. A Workday external link moves the job to the Workday queue; any other link becomes a company-site job. (Task 1 and Task 2 tests.)
4. A job counts as `applied` only after the "sent" confirmation appears, not merely after the Submit click. (Task 2 test.)
5. The daily cap of 10 holds even when more LinkedIn jobs are queued. This reuses the existing per-portal cap logic. (Task 1 test.)

---

### Task 1: LinkedIn as an apply portal (wiring)
**Files:**
- `backend/jobapp/models.py`: `linkedin` gets `PortalSettings`, seeded with the values above.
- `backend/jobapp/portals/base.py`: `can_queue`.
- `backend/jobapp/apply_queue.py`: handle `ApplyResult.external_url`.
- `backend/jobapp/main.py`: register the LinkedIn adapter with the `ApplyQueue`. The adapter class comes from Task 2; for now use a stub that is imported lazily.
- `backend/jobapp/api/settings.py`: Pacing and login-ok accept `linkedin`.
- `frontend/src/api/apply.ts` and `frontend/src/screens/Pacing.tsx`: Pacing shows LinkedIn.
- Tests.

**Interfaces:**
- `ApplyResult` gains `external_url: str | None = None`, returned when the job has no Easy Apply.
- `can_queue(job)` is True for `job.portal == "linkedin"` when `job.external_url`'s host is `linkedin.com`/`*.linkedin.com` (an Easy Apply candidate), plus the existing naukri and workday rules.
- `store_match` auto-queues these when the profile's `auto_apply` is on, with no per-portal override.
- The apply queue, on a `failed` result that carries `external_url`, sets `job.external_url` and `external_kind`:
  - Workday: status `queued`, routed to workday.
  - Anything else: status `matched`, `last_error` "Not Easy Apply — apply on the company site".
- Frontend `appliesHere` is true for a LinkedIn job whose `external_url` is on linkedin.com. It shows an Apply button, with "Open on LinkedIn" kept as the secondary action.

**Tests:**
- `test_linkedin_settings_seeded`: cap 10, gaps 300 and 900.
- `test_store_match_queues_linkedin_easy_apply_candidate`.
- `test_external_result_hands_workday_to_workday_queue`.
- `test_external_result_other_becomes_company_site`.
- `test_linkedin_daily_cap_respected`.
- vitest: a LinkedIn card shows Apply, and Pacing lists LinkedIn.

Run the full pytest and vitest suites and the build, then commit `feat(linkedin): LinkedIn as an apply portal`.

### Task 2: Easy Apply adapter
**Files:**
- Create `backend/jobapp/portals/linkedin/adapter.py` (`LinkedInAdapter`, `name="linkedin"`).
- Create `backend/jobapp/portals/linkedin/easy_apply.py`, the dialog stepper as pure page logic, so browser tests can drive it with `set_content`.
- Create `tests/fixtures/linkedin/*.html`: scrubbed copies of the recorded steps.
- Create `tests/portals/linkedin/test_easy_apply_browser.py`, marked `browser`.

**Interfaces:**
- `LinkedInAdapter(browser: BrowserManager, settings: Settings)`.
- `async apply(job, bank) -> ApplyResult`. It also has `discover` and `fetch_details`, both of which raise `NotImplementedError`, because discovery is Apify's job. It must not be registered with the scanner.
- `async run_dialog(page, bank, resume_path, company) -> ApplyResult` in `easy_apply.py`.

**Field handling:**
- The label comes from the `<label>` or `<legend>` text, with a trailing `*` meaning required.
- Kinds: text, numeric, textarea, select, radio, checkbox, and typeahead (combobox).
- Keep prefilled values.
- Resume step: if a listed resume's file name equals our resume's, select it; otherwise use `set_input_files(resume_path)`.
- "Follow <company>" checkbox on the review page: untick it.

**Tests:**
- `test_contact_step_keeps_prefill_and_advances`.
- `test_resume_step_selects_or_uploads_our_resume`.
- `test_question_answered_from_bank`.
- `test_unanswered_required_returns_needs_answer`: the result carries the question text, and Submit is never clicked.
- `test_review_submits_and_waits_for_sent_confirmation`: use a fixture whose Submit click swaps in a "Your application was sent" stand-in. Without the confirmation, the result is `failed` "No confirmation after submit".
- `test_checkpoint_url_raises_needs_login`.
- `test_no_easy_apply_returns_external_url`.

Leak-grep the fixtures. Run the full pytest suite (browser tests included), then commit `feat(linkedin): Easy Apply adapter`.

### Task 3: Live check (controller-run, with the owner)
- [ ] Dry run on one queued LinkedIn job: stop at the review page and screenshot it. Don't submit.
- [ ] With the owner's OK, submit one real application. Confirm it shows as `applied` and appears in LinkedIn's "Applied jobs".
- [ ] Deploy (build and restart) and tell the owner.
