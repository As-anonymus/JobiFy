# Interview Dates and Push Notifications Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:**
- Record interview dates and show them in an Upcoming list on Home.
- Send phone push notifications for the events that need the owner.

**Spec:** `docs/superpowers/specs/2026-12-10-app-redesign-and-takeover-design.md`, "Phase 2 features" §2 (Interview dates) and §3 (Push notifications). Binding.

## Global Constraints
- **Push payload:** a title and short text only, with the company and role. Never personal data, answers, emails or URLs that carry tokens.
- **VAPID private key:** lives only in Keychain (`webpush_vapid_private`). It is never logged, returned or committed. The public key is served at `/api/push/key`.
- **Quiet hours:** no push outside the active hours (09:00–21:00 local). Events in quiet hours are dropped, not queued.
- **Grouping:** at most one push per event kind per 10 minutes. Later events in the window fold into a summary such as "3 jobs need answers".
- **Events:**
  - new `needs_answer`;
  - portal `needs_login`;
  - application `applied`;
  - recruiter reply detected.
- **Library:** `pywebpush`. Add it to pyproject and install it into `.venv` (there is no uv on this machine).
- **TLS:** system trust via `jobapp.tls`. Never use `verify=False`.
- **Tests and commits:**
  - Commit with explicit paths, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push.
  - Tests never touch `data/jobapp.db` and never call a real push service.

## Review Focus
1. **Expired subscriptions.** A push service answering 404 or 410 deletes that subscription and never retries it.
2. **One bad subscription.** It never blocks the others, and a push failure never breaks the event that triggered it (apply or scan).
3. **Quiet hours** use the local timezone (`local_tz()`), the same as the apply queue.
4. **Interview dates.**
   - The date entered on the phone is local. It is stored as UTC and shown back as local.
   - A past interview drops off Upcoming.
5. **Push secrets.** The subscription endpoint and keys are never logged.

---

### Task 1: Backend — interview fields, Upcoming and push
**Files:**
- `models.py`:
  - `Application.interview_at: datetime|None`;
  - `Application.interview_note: str|None`;
  - a new `PushSubscription(id, endpoint unique, p256dh, auth, created_at)`;
  - a new `PushLog(kind, at)` for grouping, or an in-memory equivalent that survives a restart only as needed.
- `api/applications.py`:
  - `PUT /api/applications/{id}/interview {interview_at: ISO|null, note}` is allowed only when the status is `interview`; otherwise 409.
  - Cards and details expose `interview_at` and `interview_note`.
- `/api/home` gains `upcoming: [{app_id, company, title, interview_at, note}]`. It holds future interviews only, ascending, at most 5.
- New `push.py`:
  - `notify(kind, title, body)` applies quiet hours and grouping, then sends to every subscription.
  - The VAPID keypair is generated on first use, with the private key in Keychain.
  - Sending runs off the event loop.
  - 404 or 410 deletes the subscription.
- `api/push.py`:
  - `GET /api/push/key`;
  - `POST /api/push/subscribe {endpoint, keys:{p256dh, auth}}`;
  - `DELETE /api/push/subscribe {endpoint}`;
  - `POST /api/push/test`, which sends "Test notification" and ignores quiet hours.
- **Hooks:** call `notify` where each event is already recorded:
  - the apply queue's `needs_answer` and `applied` outcomes;
  - `needs_login` health transitions;
  - Gmail reply detection.

  Each is one line at the existing transition, and is never allowed to raise.

**Tests:**
- the interview PUT, including the 409 when not in Interview;
- `upcoming` ordering and past-date filtering;
- grouping: two needs_answer within 10 min give one push, then the summary;
- quiet hours give no send;
- 410 deletes the subscription;
- one failing subscription doesn't stop the others;
- the payload has no personal data (assert its keys and lengths);
- the hooks call notify (fake sender).

Commit `feat(phase2): interview dates, Upcoming and web push (backend)`.

### Task 2: Frontend — interview editor, Upcoming, notifications
**Files:**
- **JobDetails / Tracker:** when the status is Interview, show an "Interview" row with a date-time input and a note. Save sends the PUT. Show the date in local time.
- **Home:** an **Upcoming** section, collapsible like Live activity, listing future interviews. Hide it when empty.
- **Profile → Notifications:**
  - an Enable button calls `Notification.requestPermission()`, then `pushManager.subscribe({userVisibleOnly: true, applicationServerKey})`, then POSTs subscribe;
  - Disable unsubscribes;
  - a "Send test" button.
  - Explain that iOS needs the home-screen app (when `navigator.standalone` is false, show that hint instead of the button).
- **Service worker:** the vite-plugin-pwa config gains `push` and `notificationclick` handlers. Use `injectManifest` or `importScripts` of a small `push-sw.js`, whichever fits the current setup. Clicking opens `/` (or the app's URL from the payload `url`, which must be same-origin).

**Tests:**
- interview row visibility and save;
- Upcoming rendering and the empty state;
- the Enable flow with mocked `PushManager`;
- the iOS hint.

Keep the bundle growth under 4 KB gzip.

Commit `feat(phase2): interview dates, Upcoming and notifications (frontend)`.

### Task 3: Live check (controller)
- [ ] Deploy.
- [ ] Ask the owner to tap Enable on the phone, then send a test push.
