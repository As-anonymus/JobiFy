# Phone app redesign and Take over — design

The owner approved this on 2026-12-10 ("apply it in the app", then "build phase 1 and 2 both"). The source is the owner's pasted design brief, adapted to this app in the reply of 2026-12-10. This document records that adaptation.

## Why
The owner uses the app almost only from an iPhone, over Tailscale, often while at work. They want it fast, uncluttered and clear about what needs them. They also want to finish a stuck application from the phone themselves ("Take over") rather than only answering questions. The app runs on a company-managed Mac, so whole-desktop screen sharing was ruled out.

## Goals
- **Phase 1 (frontend-led):**
  - a new look and structure for every screen;
  - a 4-tab navigation;
  - a Home dashboard built around "Needs you";
  - Review with search and filters;
  - a Job details page;
  - answering questions one step at a time;
  - a Tracker grouped by status, with swipe;
  - Profile holding all settings;
  - toasts with Undo.
- **Phase 2 (new backend):**
  - Take over: a live view of the job's browser tab on the phone, with taps and typing relayed.
  - Interview dates and an "Upcoming" section.
  - Push notifications to the iPhone home-screen app.
  - A drag-and-drop status board on wide screens.

## Non-goals
- No new job sources (Brave search and Neo come later).
- No cover letters.
- No resume picker: one resume, uploaded byte for byte.
- No change to matching or apply logic beyond what Take over needs.

## Anti-goals
- Breaking any existing flow: answering, skipping, Apply, Company site, Mark applied, status changes, the answer bank, pacing, Workday companies or Pause.
- Decorative gradients or heavy visuals.
- Showing anything other than the job's own browser tab in Take over: no desktop and no other tabs.
- Logging or storing what the owner types in Take over. Passwords pass through it.
- Weakening access control: every new endpoint and the WebSocket are owner-only, exactly like today's API, and the server still binds to 127.0.0.1.

## Constraints (existing project)
- React + Vite PWA in `frontend/`, using vitest. FastAPI backend.
- Theme tokens live in `frontend/src/theme.css`, with light and dark palettes via `prefers-color-scheme`. Keep them and extend them.
- Build with `cd frontend && PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`. The server serves `frontend/dist`.
- Commit with explicit paths only. Never merge or push.
- Secrets live only in the macOS Keychain (`keyring`). VAPID private key: `webpush_vapid_private`.

## Approaches considered
- **A. Restyle and restructure the existing React screens (chosen).** The app is small (about 3k frontend lines), and its tests and tokens are reusable.
- **B. Rebuild on a component kit (Tailwind/shadcn).** Rejected: a large rewrite and new dependencies for no visible gain.
- **Take over transport:**
  - **Chosen:** Chrome DevTools screencast of the Playwright page (`Page.startScreencast` via `context.new_cdp_session(page)`). JPEG frames go over an owner-only WebSocket. Input goes back via `Input.dispatchMouseEvent`, `Input.dispatchTouchEvent` or `Input.insertText`, and `Input.dispatchKeyEvent` for special keys.
  - **Rejected:** VNC/Screen Sharing (whole desktop, company Mac) and periodic screenshots over HTTP polling (too slow).

## Design system (Phase 1)
- **Spacing:** an 8px scale (4, 8, 16, 24, 32, 48).
- **Shape:** cards 12px radius, 16px padding, shadow `0 1px 3px rgba(0,0,0,.08)`. In dark mode, use a 1px `--line` border instead of the shadow.
- **Type scale:** title 20/28 semibold; section 16/24 semibold; body 14/20; meta 12/16 in `--muted`.
- **Buttons:**
  - primary: solid `--accent`, 48px tall, 12px radius;
  - secondary: surface with a 1px `--line`;
  - tertiary: text only;
  - focus ring: `--ring`.
- **Chips:** 28px tall, 14px radius, icon plus text, so colour is never the only signal. Status colours: applied blue, interview amber, offer green, rejected grey, needs-you red.
- **Motion:** 150–200ms ease-out, turned off under `prefers-reduced-motion`.
- **Contrast:** every text/background pair meets WCAG AA in both themes.

## Phase 1 screens
1. **Navigation.**
   - A bottom tab bar on phones and a left rail at 900px and wider: **Home · Review · Tracker · Profile**.
   - "More" is removed. Its items (Pacing, Answer bank, Workday companies, Connections) move under Profile, and their old routes redirect.
2. **Home.**
   - Header: the greeting with the name from `/api/me`, a status dot (connected / paused), and a Pause toggle.
   - **Needs you** strip: cards for applications in `needs_answer`, portals in `needs_login`, and CAPTCHA/challenge failures. Each card has one action.
   - **Today** tiles: applied today / cap, new matches today, replies.
   - **Pipeline** bar: Applied / Interviewing / Offer / Rejected counts. Tapping a segment opens the Tracker filtered.
   - `/api/home` is extended with whatever counts are missing.
3. **Review.**
   - A search field that filters client-side by title, company or skill.
   - Scrollable filter chips: source (`found_label`), work mode, location and "posted within".
   - A segmented control: New / Needs answer / Skipped. Skipped comes from a new API filter.
   - Job cards per the design. Empty state: "All caught up. Next scan in N min."
4. **Job details** (new route `/job/:appId`).
   - Header: logo or letter, title, company, location, posted time, and source chips.
   - A match block: score and matched keywords.
   - Description, collapsed after 6 lines; skills; company.
   - A sticky bottom bar: **Apply · Skip · Company site**. In `needs_answer` it shows **Answer questions · Take over** (Take over is enabled in Phase 2).
   - The quick-apply confirm is a sheet: "Apply with Resume_Person.pdf?" (the file name comes from the API).
5. **Answer questions.**
   - One question per step, "2 of 5", using the right input (existing `QuestionInput`).
   - Back and Next; **Save & apply** on the last step. Answers are sent together, exactly as today.
6. **Tracker.**
   - Groups: Applied, Interviewing, Offer, Rejected, each with a count.
   - Swipe left on a card for a status action sheet; long-press does the same.
   - After a status change, an Undo toast shows for 5 seconds and restores the previous status.
7. **Profile.**
   - Cards: Search profiles; Resume (read-only file name, size and date); Answer bank; Portals (status, active hours, cap → Pacing); Workday companies; Connections (Gmail).
   - Existing editors are reused.
8. **Toasts.**
   - A single toast host, with Undo for Skip and status changes.
   - Skip Undo needs a new `POST /api/applications/{id}/unskip`, which returns the application to `matched` only if it was skipped by the owner in the last 10 minutes.

## Phase 2 features
1. **Take over.**
   - From a `needs_answer` job (or a `failed` one with a live-checkable reason), **Take over** calls `POST /api/applications/{id}/takeover`.
   - The apply queue runs the portal adapter in **takeover mode**: the normal flow (sign-in, draft resume, fill what the bank knows) up to the first step it can't complete. It then pauses with the page open and holds the portal lock.
   - The phone opens `/takeover/{id}`:
     - Frames stream over `WS /api/takeover/{id}/stream`: JPEG, quality 60, max width 1280, at most about 2 fps, plus the page size.
     - Taps map to page coordinates and are sent as mouse clicks. The phone keyboard's text is sent via `Input.insertText`. Enter, Backspace, Tab and the arrow keys are sent as key events. Scrolling is sent as mouse wheel.
     - Pinch-zoom is local to the phone view.
   - **I'm done** (`POST …/takeover/done`): the adapter re-reads the page.
     - A confirmation page means the application is `applied`.
     - Otherwise the adapter resumes its normal loop from the current step. Values the owner typed stay on the page.
   - **Cancel** returns the application to `needs_answer`.
   - **Idle timeout:** 15 minutes without owner input. A warning shows at 13 minutes, then the session ends as Cancel.
   - Only one take-over at a time. Other applications on that portal wait, and other portals run normally.
   - The stream shows only that one page. Popups the page opens are shown only if they belong to the same portal host; otherwise they are closed.
   - Nothing the owner types is logged. Frames are not stored.
2. **Interview dates.**
   - `Application.interview_at` (datetime) and `interview_note` (text), set from Job details or the Tracker when the status is Interview.
   - Home's **Upcoming** lists future interviews in date order.
3. **Push notifications.**
   - Web Push with VAPID. The keypair is generated once; the private key lives in Keychain and the public key is served at `/api/push/key`.
   - The phone subscribes from Profile → Notifications after the owner taps Enable. iOS needs a tap in the home-screen app.
   - Subscriptions are stored in the DB.
   - Events: new `needs_answer`; portal `needs_login`; application `applied`; recruiter reply detected.
   - Grouping: at most one push per event kind per 10 minutes, with a summary such as "3 jobs need answers".
   - No push outside the active hours (09:00–21:00).
   - The payload is a title and short text only: company and role, never personal data.
   - Library: `pywebpush`.
4. **Status board (wide screens).** At 900px and wider, the Tracker shows four columns with drag-and-drop (pointer events, no new library unless needed). Phones keep the list and swipe.

## Left to the builder
- Component names and file split.
- How to fake the CDP stream in tests: a fake CDP session and a browser test against a local page.
- The exact grouping/debounce code for push.
- The empty, loading and error states for each screen, following the existing patterns.

## Builder-check answers (2026-12-10; controller calls unless marked owner)
1. **Take-over architecture.**
   - Add a `takeover` mode to the apply contract: `adapter.apply(job, bank, *, takeover: TakeoverSession | None = None)`.
   - When the adapter reaches a step it cannot complete, and a session is present, it calls `await session.hand_over(page)` instead of returning needs_answer. That keeps the coroutine alive and blocks until done, cancel or timeout. The adapter re-reads the page after done; cancel and timeout give needs_answer.
   - The apply-queue worker for that portal is blocked for the session, and so is its lock.
   - While live, the application status is `takeover`, a new transient status shown as "Taking over".
   - On server start, `_requeue_stale` turns `takeover` back into `needs_answer`, with the event "take-over ended by restart".
   - Starting a take-over sets the status to `takeover_queued`. It runs ahead of other queued items on that portal and outside the pacing gap, but it still counts toward the daily cap.
2. **Which jobs, which portals.**
   - Naukri and Workday adapters only. "Company site" jobs have no adapter, so no Take over.
   - Eligible statuses: `needs_answer`, and `failed` whose reason is not a challenge.
   - CAPTCHA, OTP and "browser not secure" failures may be taken over, but the owner finishes that application by hand. After "I'm done" the app only checks for a confirmation. It never resumes automating a page where a challenge was passed. This matches the standing rule that automation never works around challenges.
3. **Headed browser.**
   - The browser is headed on the Mac (`headless=False`), so the laptop screen shows the window during a take-over. The owner accepted the app's visible window earlier.
   - During a take-over, set the page viewport to 1280×900 and restore it afterwards.
   - The screencast must keep working when the window is behind others. The builder verifies this with Chrome's existing flags, or adds `--disable-backgrounding-occluded-windows` and `--disable-renderer-backgrounding` for the apply contexts.
4. **Host rule.**
   - Per-portal allowlist. Naukri: `naukri.com` and its subdomains. Workday: `*.myworkdayjobs.com`, `*.myworkday.com`, `*.workday.com`.
   - A popup off the allowlist is closed.
   - If the main tab navigates off the allowlist, the stream shows a blank frame: "This step is on <host>. Finish on the laptop or Cancel." Input is ignored until it returns.
5. **Concurrency.**
   - Pause and the end of active hours do not end a live take-over, because the owner is driving. They do block a queued one from starting.
   - If the portal worker is busy, the take-over waits (`takeover_queued`). The phone shows "Waiting for the current application to finish" and can Cancel.
   - Only one take-over runs at a time across all portals. A second request returns 409.
6. **Auth.**
   - Today's auth is the Starlette session cookie (`require_owner` reads `request.session["user"]`). The WebSocket reads the same session cookie and rejects with code 4401 when the owner isn't signed in.
   - It also checks that `Origin` matches the request's own host.
   - Tailscale serve proxies WebSockets. The builder verifies this live once.
7. **Loop guard.**
   - After "I'm done" the adapter resumes once. If it pauses again on a step it cannot complete, the application goes to `needs_answer` with those questions.
   - There is no automatic re-entry into take-over. The owner can tap Take over again.
8. **Sequencing.**
   - Phase 1 is planned, built, reviewed and deployed first. The Take over button is hidden until Phase 2 ships.
   - New columns are added automatically by `backend/jobapp/migrate.py`, and existing data is preserved.
   - Frontend tests may be rewritten where screens change, but each removed assertion must be replaced by one for the new behaviour.
9. **Replies.** These already exist: Gmail reply detection records `replied` and `replied_probable` events. Home's "Replies" counts those events in the last 7 days, and push uses the same events.
10. **Smaller points.**
    - Active hours use `timeutil.local_tz()`.
    - Pushes suppressed outside the hours are dropped, since Home still shows the items.
    - Unskip works only when the latest event is a `skipped` event with `source="owner"` from the last 10 minutes.
    - The Skipped tab shows all skipped applications, with their reason.
    - The Resume card reads `Settings.resume_path`.
    - Old routes `/more`, `/more/pacing`, `/more/answers` and `/more/workday` redirect to their new places under `/profile`.
