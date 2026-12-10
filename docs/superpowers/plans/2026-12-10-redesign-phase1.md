# Phone App Redesign — Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the phone app the new look and structure: 4 tabs, a Home dashboard, Review search and filters, a Job details page, a one-question-at-a-time answer flow, a Tracker grouped by status with swipe and Undo, and a Profile hub. Phase 2 features stay hidden.

**Architecture:** The existing React screens are restyled and restructured in place, on top of new design tokens in `theme.css` and a few shared components: `Sheet`, `ToastHost` with Undo, `Segmented`, `ChipRow` and `StickyBar`. The backend gains small additions only: Home pipeline counts, Review's skipped list, unskip, setting a status back to applied (for Undo), and resume info.

**Tech Stack:** React 18 + react-router + @tanstack/react-query + vitest (`frontend/`); FastAPI + SQLAlchemy (`backend/jobapp/api/`).

**Spec:** `docs/superpowers/specs/2026-12-10-app-redesign-and-takeover-design.md` (sections "Design system", "Phase 1 screens", and builder-check answers 8 and 10).

## Global Constraints
- **Tokens:**
  - Keep the existing tokens and light/dark palettes in `frontend/src/theme.css`.
  - Add `--space-1..6` = 4, 8, 16, 24, 32, 48px and `--radius-card: 12px`, `--radius-chip: 14px`.
  - Shadow `--shadow-card: 0 1px 3px rgba(0,0,0,.08)`. In dark mode, use a 1px `--line` border instead.
  - Status colours: `--st-applied` blue, `--st-interview` amber, `--st-offer` green, `--st-rejected` grey, `--st-needs` red. Each has a light and a dark value, and each text/background pair meets WCAG AA (≥ 4.5:1).
- **Type:** title 20/28 600; section 16/24 600; body 14/20; meta 12/16 in `--muted`.
- **Buttons:** primary is solid `--accent`, 48px tall, 12px radius. Secondary is a surface with a 1px `--line`. Tertiary is text only. Focus shows `--ring`.
- **Chips:** 28px tall, 14px radius, icon plus text; colour is never the only signal.
- **Motion:** 150–200ms ease-out, none under `prefers-reduced-motion: reduce`.
- **Tabs:** exactly Home `/`, Review `/review`, Tracker `/tracker`, Profile `/profile`. A bottom bar below 900px; a left rail at 900px and wider.
- **Old routes redirect:**
  - `/more` → `/profile`
  - `/more/pacing` → `/profile/pacing`
  - `/more/answers` → `/profile/answers`
  - `/more/workday` → `/profile/workday`
  - `/profiles` → `/profile`
  - `/profiles/new` → `/profile/search/new`
  - `/profiles/:id` → `/profile/search/:id`
- **Phase 2's Take over button is not rendered in Phase 1.**
- **Tests:** frontend tests may be rewritten where screens change, but every removed assertion gets a replacement for the new behaviour.
- **Baselines:** backend 899 / browser 98 / vitest 119.
- **Build:** `cd frontend && PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`.
- **Commits:** explicit paths only (`git commit -- <paths>`), ending with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push.

## Review Focus
1. **Old links still work.** A bookmarked `/more/answers` or `/profiles/3` lands on the same editor. *Task 1: `redirects old More and Profiles routes`.*
2. **Undo after the item has moved on.** Undo of a skip after the 10-minute window, or after the item was already re-queued, shows "Can't undo" and changes nothing. *Task 2: `test_unskip_only_recent_owner_skip`; Task 6: `undo failure shows a toast and keeps state`.*
3. **Answer stepper.** A required question left empty blocks Next, Back keeps typed answers, and Save & apply sends all answers exactly once. *Task 5: `stepper validates, keeps answers on back, submits once`.*
4. **Swipe on a Tracker card.** A swipe must not trigger a tap or navigation, and the action sheet only offers statuses allowed from the current one. *Task 6: `swipe opens sheet without navigating; options per status`.*
5. **Dark mode contrast** for status chips and primary buttons. *Task 1: `status tokens meet AA in light and dark` (computed from the token values).*

---

### Task 1: Foundations — tokens, shared components, navigation, Profile hub

**Files:**
- Modify: `frontend/src/theme.css`, `frontend/src/components/TabBar.tsx`, `frontend/src/App.tsx`
- Create:
  - `frontend/src/components/Sheet.tsx`
  - `frontend/src/components/ToastHost.tsx` (context `useToast()`; `show({text, undo?: () => Promise<void>})`)
  - `frontend/src/components/Segmented.tsx`
  - `frontend/src/components/StickyBar.tsx`
  - `frontend/src/screens/ProfileHub.tsx`
  - `frontend/src/theme.contrast.test.ts`
- Modify (move):
  - `More.tsx` → its content moves into `ProfileHub.tsx`; delete `More.tsx` and its test after porting the assertions.
  - `Profiles.tsx` list → a "Search profiles" card on ProfileHub.
- Test: `frontend/src/App.test.tsx` (create if missing), `frontend/src/screens/ProfileHub.test.tsx`, `frontend/src/components/ToastHost.test.tsx`

**Interfaces:**
- Produces:
  - `<Sheet open onClose title>{children}</Sheet>`
  - `useToast().show({ text: string, undo?: () => Promise<void> })`. An Undo failure shows "Can't undo".
  - `<Segmented options={[{value,label,count?}]} value onChange/>`
  - `<StickyBar>{buttons}</StickyBar>`
  - The routes listed in Global Constraints.
  - `/profile` hub cards: Search profiles, Resume (uses `GET /api/resume` from Task 2; shows "—" until that exists), Answer bank, Portals & pacing, Workday companies, Connections.

- [ ] **Step 1: Write the failing tests**
  - `TabBar renders exactly Home, Review, Tracker, Profile`
  - `redirects old More and Profiles routes`: for each old path, the new screen's heading is shown.
  - `ProfileHub shows the six cards and links to the existing editors`
  - `toast shows Undo and calls it; failure shows "Can't undo"`
  - `status tokens meet AA in light and dark`: parse `theme.css`, compute the contrast of each `--st-*` against `--surface` and of `--on-accent` on `--accent`, and assert ≥ 4.5.
- [ ] **Step 2:** Run `npx vitest run`. Expect the new tests to FAIL.
- [ ] **Step 3: Implement.** The left rail is CSS only, at `@media (min-width:900px)`. Mount `ToastHost` once in `App`.
- [ ] **Step 4:** Run the full vitest suite and the build. Expect all to pass.
- [ ] **Step 5:** Commit `feat(ui): design tokens, shared sheet/toast/segmented, 4-tab nav and Profile hub`.

### Task 2: Backend additions for the redesign

**Files:**
- Modify: `backend/jobapp/api/home.py`, `backend/jobapp/api/applications.py`, `backend/jobapp/api/schemas.py`
- Create: `backend/jobapp/api/resume.py` (router registered where the other routers are)
- Test: `tests/api/test_home.py`, `tests/api/test_applications.py`, `tests/api/test_resume.py`

**Interfaces:**
- **Home:** `GET /api/home` adds:
  - `pipeline: {applied:int, interview:int, offer:int, rejected:int}` (current status counts);
  - `today.new_matches: int` (applications created today in local time);
  - `replies_7d: int` (`replied` + `replied_probable` events in the last 7 days).
- **Review:** `GET /api/review` adds `skipped: list[ApplicationCard]`: the 50 most recent `skipped`, newest first, each card's `last_error` holding the skip reason if there is one.
- **Unskip:** `POST /api/applications/{id}/unskip` returns `ApplicationCard`. It requires status `skipped` and the latest event to be kind `skipped`, `source="owner"`, within the last 10 minutes. Otherwise it returns 409 "Can't undo". On success: status `matched`, plus event `unskipped` from source `owner`.
- **Status:** `POST /api/applications/{id}/status` also accepts `"applied"`, but only from `interview`, `rejected` or `offer` (this is for Undo).
- **Resume:** `GET /api/resume` returns `{name, size_bytes, modified_at}` from `Settings.resume_path`, or 404 when the file is missing.

- [ ] **Step 1: Write the failing tests**
  - `test_home_pipeline_and_new_matches_and_replies_7d`
  - `test_review_includes_recent_skipped_newest_first`
  - `test_unskip_only_recent_owner_skip`, covering:
    - success within 10 min;
    - 409 after 11 min;
    - 409 when the skip source is `system`;
    - 409 when the status is not skipped.
  - `test_status_back_to_applied_only_from_outcomes`
  - `test_resume_info_and_404`
  - Every endpoint is owner-only: a request without a session returns 401.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/api -q`. Expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run `.venv/bin/pytest -q` (expect 899 + new) and `.venv/bin/pytest -m browser -q` (98).
- [ ] **Step 5:** Commit `feat(api): home pipeline, skipped review list, unskip, status undo, resume info`.

### Task 3: Home dashboard

**Files:**
- Modify: `frontend/src/screens/Home.tsx`, `frontend/src/api/types.ts`
- Test: `frontend/src/screens/Home.test.tsx`

**Interfaces:**
- Consumes: the Task 2 home fields and the Task 1 components.

Layout, top to bottom:
1. **Header:** the greeting with the name, a status dot ("Connected" or "Paused"), and the Pause/Resume toggle (existing endpoints).
2. **Needs you strip:**
   - one card per `needs_you` item, with an action: Answer → `/job/:id`, and Retry or Open for failed items;
   - one card per portal whose `health === "needs_login"`, with "Log in on the Mac" text and the existing login-ok action.
3. **Today tiles:** applied/cap per portal summed, new matches, replies (7d).
4. **Pipeline bar:** four segments; tapping one navigates to `/tracker?status=<s>`.
5. **Portal status rows:** the existing info (scanning, applying, queued, next scan), restyled.

- [ ] **Step 1: Write the failing tests.** Cover each section's rendering from fixture data, pipeline navigation, the Pause toggle call, and the needs-login card. Port the existing Home assertions.
- [ ] **Step 2:** Run vitest. Expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run vitest and the build. Expect PASS.
- [ ] **Step 5:** Commit `feat(ui): Home dashboard with Needs you, today, pipeline`.

### Task 4: Review — search, filters, segments, new job card

**Files:**
- Modify: `frontend/src/screens/Review.tsx`, `frontend/src/components/JobCard.tsx`
- Test: `frontend/src/screens/Review.test.tsx`, `frontend/src/components/JobCard.test.tsx`

**Interfaces:**
- Consumes: `GET /api/review` (`ready`, `needs_answer`, `skipped`), `found_label`, Task 1's `Segmented`, `Sheet` and `useToast`, and Task 2's unskip.

Behaviour:
- **Segmented:** New (ready) / Needs answer / Skipped, each with a count.
- **Search:** filters client-side, case-insensitive, over title, company and skills.
- **Chip row:** source (`found_label` values present), work mode, and "Posted ≤ 1d / 3d / 7d". Chips combine with AND.
- **Card:**
  - letter logo, title, company · location, up to 3 tags;
  - quick Apply icon button (the existing apply rules: Workday → apply, company site → link, invite rules unchanged) and a ⋯ menu (Skip, Company site);
  - tapping the card opens `/job/:id`.
- **Skip:** shows a toast with Undo, which calls unskip.
- **Empty state:** "All caught up. Next scan in N min" (from `/api/home` portals' `next_scan_at`, minimum over portals).

- [ ] **Step 1: Write the failing tests:**
  - `filters by search text`
  - `source chip filters`
  - `segments show counts and lists`
  - `skip shows Undo and unskip restores`
  - `tapping card opens job details`
  - `quick Apply follows existing rules`

  Port the existing Review assertions, including the invite and Workday cases.
- [ ] **Step 2:** Run vitest. Expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run vitest and the build. Expect PASS.
- [ ] **Step 5:** Commit `feat(ui): Review search, filters, segments, new job card`.

### Task 5: Job details page and one-question-at-a-time answers

**Files:**
- Create: `frontend/src/screens/JobDetails.tsx`, `frontend/src/components/AnswerStepper.tsx`
- Modify: `frontend/src/App.tsx` (route `/job/:appId`), `frontend/src/screens/Review.tsx` (the needs-answer flow uses the stepper)
- Test: `frontend/src/screens/JobDetails.test.tsx`, `frontend/src/components/AnswerStepper.test.tsx`

**Interfaces:**
- Consumes:
  - `GET /api/applications/{id}` (the existing ApplicationDetail);
  - `POST …/apply`, `…/skip`, `…/answers` (existing; the body is unchanged: all answers in one request);
  - `GET /api/resume`;
  - `QuestionInput` (existing).

**Job details:**
- **Header:** letter logo, title, company, location, posted time, chips (portal label, `found_label`).
- **Match block:** score and matched keywords as tags.
- **Description:** collapsed after 6 lines, with a "Show more" toggle.
- **Skills.**
- **StickyBar by status:**
  - `matched`: **Apply** (primary) · Skip · Company site. An external non-Workday job shows Company site + Mark applied instead, as today.
  - `needs_answer`: **Answer questions** (opens the stepper).
  - Other statuses: the status chip and the timeline (the existing ApplicationDetail content).
- **Apply confirm:** Apply opens a Sheet: "Apply with <resume name>?" with a primary **Confirm apply** button that calls the apply endpoint.
- **Routes:** the Tracker detail route `/tracker/:id` keeps working. It may render `JobDetails`.

**AnswerStepper:**
- Shows one question per step with "n of N".
- Next is disabled until the current answer is valid (the existing `isAnswered` rules, including the date kinds).
- Back keeps answers.
- The last step's button is **Save & apply**, which submits once and disables while pending.

- [ ] **Step 1: Write the failing tests:**
  - `details shows header, match, collapsible description`
  - `sticky bar actions per status`
  - `apply confirm sheet calls apply once`
  - `stepper validates, keeps answers on back, submits once`
  - `date question uses month picker in stepper`
- [ ] **Step 2:** Run vitest. Expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run vitest and the build. Expect PASS.
- [ ] **Step 5:** Commit `feat(ui): Job details page and step-by-step answers`.

### Task 6: Tracker — grouped list, swipe status, Undo

**Files:**
- Modify: `frontend/src/screens/Tracker.tsx`, `frontend/src/screens/ApplicationDetail.tsx` (restyle)
- Test: `frontend/src/screens/Tracker.test.tsx`

**Interfaces:**
- Consumes: `GET /api/applications`, `POST …/status` (now also `applied` from outcomes), `useToast`, `Sheet`, and the `?status=` query from Home.

Behaviour:
- **Groups:** Applied, Interviewing (`interview`), Offer, Rejected. Each header shows a count. Other statuses (queued, applying, failed, needs_answer) are listed in an "In progress" group at the top, only when it is non-empty.
- **Card:** company, title, applied date, and last activity text (latest event, e.g. "Recruiter viewed · 1d").
- **Swipe left** (pointer events, a threshold of 64px) or long-press (500ms) opens a Sheet with the allowed next statuses:
  - from applied: Interview, Rejected, Offer;
  - from interview: Offer, Rejected;
  - from offer or rejected: Back to applied.
- **Undo:** after a change, a toast with Undo restores the previous status through the same endpoint.
- **Navigation:** a swipe never navigates; a tap opens `/job/:id`.
- **Filter:** `?status=` pre-filters to that group.

- [ ] **Step 1: Write the failing tests:**
  - `groups with counts`
  - `swipe opens sheet without navigating; options per status`
  - `status change shows Undo and undo restores`
  - `undo failure shows a toast and keeps state`
  - `query status filters`

  Port the existing Tracker assertions.
- [ ] **Step 2:** Run vitest. Expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run vitest and the build. Expect PASS.
- [ ] **Step 5:** Commit `feat(ui): Tracker groups, swipe to change status, Undo`.
