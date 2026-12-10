# LinkedIn Apply-link Check and Take over Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:**
1. Each day, the app opens up to 20 matched LinkedIn jobs that have no Easy Apply. It reads where their Apply button leads; a Workday link puts the company on the Workday scan list and routes the job to the Workday queue.
2. **Take over:** the owner finishes a stuck application from the phone through a live view of the job's browser tab.

**Owner decisions (2026-12-11):**
- "yes" to the daily link check of up to 20 LinkedIn pages.
- Take over moves ahead of resume tailoring.
- Companies are added only from real links seen. Never guess or probe Workday URLs.

**Spec for Take over:** `docs/superpowers/specs/2026-12-10-app-redesign-and-takeover-design.md`, the "Phase 2 features" §1 and the builder-check answers 1–8. These are binding, with one extension: **LinkedIn is a Take over portal too**, with the allowlist `linkedin.com` and its subdomains. Easy Apply challenges follow answer 2: the owner finishes by hand, and automation never resumes on a page where a challenge was passed.

## Global Constraints
- **No stealth:**
  - no fingerprint or user-agent changes;
  - no CAPTCHA solving.
  - Any checkpoint, CAPTCHA or "unusual activity" during the link check raises `PortalNeedsLogin` and stops the check for the day. This is the same health and message as Easy Apply.
- **Take over privacy:**
  - nothing the owner types is logged or stored;
  - frames are never written to disk or the database;
  - the WebSocket is owner-only (session cookie, `Origin` check, close code 4401).
- **Commits:** explicit paths (`git commit -- <paths>`), ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push.
- **Tests:** never touch `data/jobapp.db`. Browser tests use local pages only, never a real portal.
- **Verify:**
  - `.venv/bin/pytest -q` (including browser tests);
  - vitest: `cd frontend && PATH=$HOME/.local/node/bin:$PATH npx vitest run`;
  - build: `PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`.

## Review Focus
1. **Challenge during the link check.** A checkpoint page stops the check at once, sets LinkedIn `needs_login`, and no further pages are opened that day. (Task 1 test.)
2. **Cap and hours.** The link check never exceeds 20 pages per local day and never runs outside LinkedIn's active hours. It shares the LinkedIn portal lock with Easy Apply, so the two never run at the same time. (Task 1 test.)
3. **Typed text stays private.** Typed text never reaches logs: assert on caplog during an input relay. (Task 2 test.)
4. **Takeover ends cleanly.**
   - A restart during a take-over returns the application to `needs_answer`, with the event "take-over ended by restart".
   - The portal lock is released when the session ends: done, cancel, timeout or WebSocket drop.

   (Task 2 tests.)
5. **Off-allowlist navigation.** It blanks the stream and ignores input, and popups that are off the allowlist are closed. (Task 2 test.)

---

### Task 1: LinkedIn Apply-link check and Workday harvest
**Files:**
- New `backend/jobapp/portals/linkedin/linkcheck.py`.
- `scanner.py` or `apply_queue.py`: schedule it, whichever owns the LinkedIn lock cleanly.
- `models.py`:
  - `Job.link_checked_at: datetime|None`;
  - `PortalSettings.linkcheck_daily_cap: int = 20`, seeded for linkedin.
- `ingest.py`: a careers-source Workday link → `_upsert_workday_company(source="careers")`, if that isn't already done.
- `apply_queue._hand_off`: a Workday hand-off from a LinkedIn Easy Apply attempt also upserts the WorkdayCompany (`source="linkedin"`).

**Behaviour:**
1. **Schedule.** Once an hour, within LinkedIn's active hours and only when the app and LinkedIn are not paused and LinkedIn's health is `ok`.
2. **Selection.** Pick matched or ready LinkedIn applications whose job has `link_checked_at` null and `external_kind` in (null, "other") with a linkedin.com `external_url`. Take the newest first, until today's count reaches `linkcheck_daily_cap`.
3. **Per job.** Under the LinkedIn portal lock, in the `linkedin` browser context:
   - open the job page;
   - reuse `easy_apply`'s page wait and challenge check;
   - read the button:
     - **Easy Apply:** leave the job as is and set `link_checked_at`;
     - **external link:** unwrap it (`unwrap_link`) and set `job.external_url`/`external_kind`.
       - **Workday:** upsert the WorkdayCompany (`source="linkedin"`). The application is now routed to Workday: if auto-apply is on, queue it as a Naukri→Workday hand-off is queued today.
       - **Other:** the job becomes a company-site job.
   - set `link_checked_at`.
4. **Gap.** A random 30–90 s gap between pages.
5. **Activity.** Write a ScanLog row `portal="linkedin_links"` with stats `{checked, workday, easy, other}`, so it shows in the activity feed.

**Tests:**
- `test_linkcheck_workday_link_adds_company_and_routes_job`
- `test_linkcheck_easy_apply_job_unchanged_but_marked_checked`
- `test_linkcheck_other_link_becomes_company_site`
- `test_linkcheck_daily_cap_and_hours`
- `test_linkcheck_challenge_sets_needs_login_and_stops`
- `test_linkcheck_skips_when_paused_or_needs_login`
- `test_easy_apply_workday_handoff_upserts_company`

Use local fixture pages with fakes for the browser (follow `tests/portals/linkedin`).

Commit `feat(linkedin): daily Apply-link check feeds the Workday list`.

### Take over wire protocol (binding for Tasks 2 and 3)
All WebSocket messages are JSON text frames.

**Server → client**
- `{"type":"state","state":"waiting"|"live"|"offhost"|"warning"|"ended","host":str?,"reason":str?,"status":str?}`
  - `waiting`: `takeover_queued`.
  - `offhost`: the main tab is on a non-allowlisted host, given in `host`.
  - `warning`: 2 minutes of idle time are left.
  - `ended`: the session ended. `reason` is one of "done", "cancel", "timeout" or "restart"; `status` is the application's new status.
- `{"type":"frame","data":<base64 jpeg>,"w":int,"h":int}`: `w` and `h` are page CSS pixels, the coordinate space for input.

**Client → server**
- `{"type":"tap","x":float,"y":float}` in page CSS pixels.
- `{"type":"text","text":str}`
- `{"type":"key","key":"Enter"|"Backspace"|"Tab"|"Escape"|"ArrowUp"|"ArrowDown"|"ArrowLeft"|"ArrowRight"}`
- `{"type":"wheel","x":float,"y":float,"dy":float}`

Each client message counts as owner input, which resets the idle timer.

**HTTP**
- `POST /api/applications/{id}/takeover` → 202 `{status}`. Returns 409 with `detail` when another session is live or the application isn't eligible.
- `POST /api/takeover/{id}/done` → 204.
- `POST /api/takeover/{id}/cancel` → 204.
- Eligibility is exposed on application cards as `can_takeover: bool`.

### Task 2: Take over backend
**Spec:** Phase 2 §1 and builder-check answers 1–7, with LinkedIn added.

**Files:**
- New `backend/jobapp/takeover.py`:
  - `TakeoverSession` with `hand_over(page)`, `done()`, `cancel()`, idle timeout 15 min with a warning at 13;
  - CDP screencast: JPEG quality 60, max width 1280, about 2 fps;
  - input relay;
  - allowlist.
- `apply_queue.py`: the `takeover_queued`/`takeover` statuses, priority, cap counting, and `_requeue_stale`.
- Adapters: Naukri, Workday and LinkedIn accept `takeover=`.
- New `api/takeover.py`:
  - `POST /api/applications/{id}/takeover` (409 when another session is live; eligible statuses per answer 2);
  - `POST /api/takeover/{id}/done` and `/cancel`;
  - `WS /api/takeover/{id}/stream`, which carries frames plus page size out, and taps, text, keys and wheel in.
- `browser.py`: `--disable-backgrounding-occluded-windows` and `--disable-renderer-backgrounding` for apply contexts, if they're needed.

**Tests:**
- the session lifecycle: done → re-read; done on a confirmation → applied; cancel; timeout;
- the loop guard (answer 7);
- lock release on every end;
- restart requeue;
- 409 for a second take-over;
- auth: no cookie → 4401, and a bad Origin is rejected;
- allowlist blanking and popup closing;
- caplog shows no typed text;
- a fake CDP session for the frame and input mapping;
- one browser test against a local page: a screencast frame arrives and a click lands.

Commit `feat(takeover): live take-over sessions (backend)`.

### Task 3: Take over frontend
**Files:**
- New `screens/Takeover.tsx` at `/takeover/:appId`:
  - the frame canvas;
  - tap → page coordinates;
  - a hidden input that captures the phone keyboard, sending text via insertText and special keys as key events;
  - wheel and two-finger scroll;
  - local pinch-zoom;
  - "I'm done", Cancel, the idle-warning banner at 13 min, a waiting state for `takeover_queued`, and the off-allowlist notice.
- JobDetails and Needs you: show the **Take over** button for eligible applications, per answer 2.
- The status label "Taking over".

**Tests:**
- coordinate mapping;
- keys vs text;
- the done/cancel calls;
- the waiting state;
- the idle warning;
- the button shown only for eligible statuses and portals.

Commit `feat(takeover): phone take-over screen`.

### Task 4: Live check (controller)
- [ ] Link check: run once on real matched LinkedIn jobs within the cap, and confirm the Workday companies added.
- [ ] Take over: verify Tailscale proxies the WebSocket, then take over one `needs_answer` application to its current step and Cancel. Don't submit without the owner.
- [ ] Deploy.
