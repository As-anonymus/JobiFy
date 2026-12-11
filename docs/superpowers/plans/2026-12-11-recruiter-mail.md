# Recruiter Mail + Mail Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Email recruiters from the owner's Gmail, send one automatic follow-up after 4 days without a reply, detect replies in the thread, and show it all in a Mail tracker.

**Architecture:** A new `Mail` row per application stores state, thread and timestamps. `MailWorker` (asyncio, like LinkChecker) runs every 5–10 min. Each pass it sends due first mails, then due follow-ups, then checks the threads of sent mail for replies. `GmailClient` gains `send()` and `thread()`. The apply queue queues a mail when an application is applied or handed off.

**Tech Stack:** FastAPI, SQLAlchemy/SQLite, httpx (Gmail REST), `email.message.EmailMessage`, React/Vite + react-query, vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-recruiter-mail-design.md` (it builds on §7.5 of `docs/superpowers/specs/2026-12-04-job-app-design.md`).

## Global Constraints
- **No LLM** writes any mail. Templates only.
- **Placeholders:** `{role}`, `{company}`, `{matched_skills}`, `{name}`. A placeholder the template does not know stays as literal text; it never raises.
- **Subject:** `Application: {role} — {name}`. The follow-up subject is `Re: ` + the first subject.
- **Sender name:** answer-bank `First name` + ` ` + `Last name`, with normal capitals. Use `get_owner_name(session)` in `jobapp/answers.py` if it exists; otherwise add it. When either entry is blank, nothing sends, and the mail stays `pending` with error `Add your first and last name to the answer bank`.
- **Daily cap:** `AppSettings.daily_mail_cap` (default 15) counts first mails and follow-ups sent in the current local day together.
- **Dedupe:** never mail an address that got a first mail in the last 30 days. Never mail twice about the same company + role (case-insensitive). A mail blocked by dedupe becomes `skipped` with the reason in `error`.
- **Follow-up:** exactly one, `AppSettings.followup_days` (default 4) after `sent_at`. It is sent in the same thread with `In-Reply-To`/`References` set to the first message's `Message-ID` and no attachment. It is cancelled (`followup_state="cancelled"`) when a reply is seen or the application status is `interview`, `rejected` or `offer`.
- **Sending window:** Mon–Fri, 09:00–19:00 local (`timeutil.local_tz()`). Nothing sends while `AppSettings.paused` or while `AppSettings.mail_enabled` is false. The reply check runs whenever Gmail is connected, paused or not.
- **Master switch:** `AppSettings.mail_enabled` defaults to **False**.
- **Gmail scopes:** connect asks for `gmail.readonly` and `gmail.send`. `AppSettings.gmail_can_send` is set True in the callback only when the granted scope includes `https://www.googleapis.com/auth/gmail.send`. A Gmail 403 on send sets it to False and leaves the mail `pending` with error `Reconnect Gmail to allow sending`.
- **Attachment:** `resume_versions.resume_for(session, job.id)` is attached byte-for-byte as `application/pdf`, under its file name. If the file is missing, the mail fails with `Resume file not found`.
- **Recipient:** the first address only (`job.emails[0]`, else `job.invite_reply_to`).
- **Security:**
  - Never log mail bodies, tokens or attachment bytes. Logging the application id and state is fine.
  - Tests use `httpx.MockTransport`. No real Gmail calls.
  - The fixtures and committed files must not contain the owner's real name, email or phone. Leak-grep before commit: `<owner-email>|<owner-phone>|<first-name>|<last-name>`. The default resume file name in config is pre-existing and allowed.
- Don't delete or recreate `data/jobapp.db`. New columns and tables come via `migrate.py`/`create_all`, as the app already does.
- **Commits:** `git commit -m ... -- <paths>`, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No push or merge.

## Review Focus
1. **A reply arriving before the follow-up is due** must cancel the follow-up. A pass that both checks replies and sends follow-ups checks replies first. Test `test_reply_before_followup_cancels_it`.
2. **The cap must hold across restarts:** it is counted from `Mail.sent_at`/`followup_sent_at` in the DB, not from memory. Test `test_cap_counts_followups_and_survives_new_worker`.
3. **The owner's own messages in the thread are not replies.** The first mail and the follow-up are from the owner. Only a message whose From address differs from the connected account counts. Test `test_own_messages_are_not_replies`.
4. **A Gmail outage or revoked token** must not mark mail failed. It stays pending, and the worker keeps running. Test `test_gmail_not_connected_leaves_mail_pending`.
5. **Pause in the middle of a pass:** each send re-reads `paused`/`mail_enabled` before sending. Test `test_pause_stops_sending_between_mails`.

---

### Task 1: Backend — Mail model, Gmail send, MailWorker, hooks, API

**Files:**
- Modify: `backend/jobapp/models.py`
  - new `Mail` table;
  - `AppSettings`: `mail_enabled: bool=False`, `followup_days: int=4`, `followup_template: str|None=None` (None means `DEFAULT_FOLLOWUP`), `gmail_can_send: bool=False`.
- Modify: `backend/jobapp/gmail.py`
  - `GMAIL_SEND_SCOPE`;
  - `GmailClient.send(raw: bytes, thread_id: str|None) -> tuple[str, str]` returns (gmail_id, thread_id). It POSTs `/messages/send` with `{"raw": base64url, "threadId"?}` and raises `GmailSendForbidden` on 403;
  - `GmailClient.thread(thread_id) -> list[dict]` returns `[{"from": str, "snippet": str, "internal_date": datetime, "message_id": str}]` from GET `/threads/{id}?format=metadata&metadataHeaders=From&metadataHeaders=Message-ID`;
  - `GmailClient.profile_email() -> str` from GET `/profile` (`emailAddress`), cached.
- Modify: `backend/jobapp/auth.py`: the gmail client scope includes both scopes. The callback requires readonly as today and sets `AppSettings.gmail_can_send` from the granted scope.
- Create: `backend/jobapp/mailer.py`:
  - `DEFAULT_FOLLOWUP`;
  - `render(template, job, app, name) -> str`;
  - `compose(...) -> EmailMessage`;
  - `queue_mail(session, app, source) -> Mail | None`;
  - `class MailWorker`.
- Modify: `backend/jobapp/apply_queue.py` `_record`: after an `applied` outcome or a hand-off, call `mailer.queue_mail(session, app, "auto")`.
- Modify: `backend/jobapp/main.py`: create `app.state.mail_worker = MailWorker(lambda: Session(engine), gmail_factory)` when the scheduler is enabled. Start and stop it with the other workers.
- Create: `backend/jobapp/api/mail.py`, with its router included in main:
  - `GET /api/mail?state=waiting|followed_up|replied|problem` returns `{"items": [MailOut], "counts": {...}}`;
  - `POST /api/applications/{id}/mail` returns 201 with MailOut, 409 when a mail exists or no address, or 400 when the template or name is missing.
- Modify: `backend/jobapp/api/settings.py` and its schemas: app settings in/out gain `mail_enabled`, `followup_days` (1–14), `followup_template`, `daily_mail_cap` (if not already exposed).
- Modify: `backend/jobapp/api/connections.py`: `gmail` becomes `{"connected": bool, "can_send": bool}`.
- Modify: `backend/jobapp/chips.py`: add the `followed_up` chip (label "Followed up") after `mail_sent`.
- Modify: application card/detail serializers (`api/applications.py`): add `mail: MailOut | None`.
- Test:
  - `tests/test_mailer.py`;
  - `tests/test_gmail_send.py`;
  - `tests/test_api_mail.py`;
  - extend `tests/test_apply_queue.py` (hook) and `tests/test_auth*.py` (scope flag).

**Interfaces (produced, the frontend relies on these):**
- `Mail` columns:
  - `id`, `application_id` (FK, unique), `to_addr`, `subject`;
  - `state`: `pending|sent|replied|failed|skipped`;
  - `source`: `auto|owner`;
  - `gmail_id`, `thread_id`, `message_id` (RFC Message-ID of the first mail);
  - `queued_at`, `sent_at`;
  - `followup_due_at`, `followup_sent_at`, `followup_state`: `none|due|sent|cancelled`;
  - `replied_at`, `reply_snippet` (≤200 chars), `error`.
- `MailOut` JSON:
  - `{id, application_id, company, role, to_addr, state, sent_at, followup_due_at, followup_sent_at, followup_state, replied_at, reply_snippet, error, gmail_url}`;
  - `gmail_url` = `https://mail.google.com/mail/u/0/#all/<thread_id>`, or null;
  - all datetimes are ISO UTC.
- Tracker buckets for `GET /api/mail?state=`:
  - `waiting` = sent, no reply, follow-up not sent;
  - `followed_up` = follow-up sent, no reply;
  - `replied` = state replied;
  - `problem` = pending with error, failed or skipped;
  - `counts` has those four keys plus `queued` (pending without error).
- Event kinds on the application timeline (source `gmail`):
  - `mail_sent` (detail = to_addr);
  - `followed_up`;
  - `replied` (detail = snippet);
  - `mail_failed` (detail = error).

- [ ] **Step 1: Write failing tests.** Each test drives a `GmailClient` over `httpx.MockTransport` and a fake clock and rng.
  - `test_mailer.py`:
    - `test_render_fills_placeholders_and_keeps_unknown`
    - `test_compose_has_from_name_subject_and_pdf_attachment` (parse the bytes back with `email.message_from_bytes`; the attachment bytes equal the file bytes)
    - `test_queue_mail_skips_without_address_or_template`
    - `test_queue_mail_dedupes_address_30_days_and_company_role`
    - `test_worker_sends_pending_in_window_only` (Saturday and 20:00 local send nothing)
    - `test_worker_respects_master_switch_and_pause`
    - `test_followup_sent_after_4_days_in_same_thread` (asserts `threadId` in the request and the `In-Reply-To` header)
    - `test_reply_before_followup_cancels_it`
    - `test_own_messages_are_not_replies`
    - `test_interview_status_cancels_followup`
    - `test_cap_counts_followups_and_survives_new_worker`
    - `test_gmail_not_connected_leaves_mail_pending`
    - `test_send_403_marks_gmail_cannot_send`
    - `test_pause_stops_sending_between_mails`
    - `test_reply_sends_push_reply` (monkeypatch `push.notify`; asserts kind `"reply"`, url `"/tracker/mail"`)
  - `test_api_mail.py`:
    - list buckets and counts;
    - the manual send endpoint: 201, 409 duplicate, 409 no address;
    - settings round-trip of the new fields;
    - connections `can_send`.
  - Apply-queue hook: an applied result queues a `Mail` when the job has emails, and doesn't when it has none.
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_mailer.py tests/test_api_mail.py tests/test_gmail_send.py`. Expected: FAIL (imports missing).
- [ ] **Step 3: Implement.** The `MailWorker` pass order is:
  1. Reply check over mails with `state="sent"` and `sent_at` within 30 days.
  2. Cancel follow-ups for apps in interview, rejected or offer.
  3. Send pending first mails, oldest first.
  4. Send due follow-ups.

  Between steps 3 and 4, stop when the cap is reached. Sleep `rng.uniform(300, 600)` between passes, with an injectable sleep. Each send opens its own DB session commit, so a crash mid-pass loses at most one mail. Push on reply: `push.notify("reply", "Recruiter replied", f"{company} - {role}", "/tracker/mail")`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: all pass (about 1240+).
- [ ] **Step 5:** Back up the DB first: `cp data/jobapp.db data/jobapp.db.bak-mail`. Restart the server: `launchctl kickstart -k gui/$(id -u)/com.jobapp.server`. Check `curl -s localhost:8000/api/health` and confirm the new columns exist.
- [ ] **Step 6:** Leak-grep, then commit: `feat(mail): recruiter emails with one automatic follow-up and reply tracking (backend)`.

### Task 2: Frontend — Mail tracker, Send email, settings

**Files:**
- Create: `frontend/src/screens/MailTracker.tsx` + `MailTracker.test.tsx`. Route `/tracker/mail`, registered **before** `/tracker/:appId` in `App.tsx`.
- Modify: `frontend/src/screens/Tracker.tsx`: a header pill link "Mail" with the `waiting + followed_up` count.
- Modify: `frontend/src/screens/JobDetails.tsx`: a "Recruiter email" section.
  - With `data.mail`: it shows state, to, sent date, follow-up date or "Followed up", the reply snippet and "Open in Gmail".
  - Without mail: a **Send email** button (POST `/api/applications/{id}/mail`, toast on 4xx) when the job has an address and the status is applied, or the external/company-site status.
- Modify: `frontend/src/screens/ProfileHub.tsx` Connections card, Gmail row:
  - "Read only — reconnect to send" plus a Reconnect link (`/auth/gmail/connect`) when `connected && !can_send`;
  - a "Recruiter emails" switch (`mail_enabled`);
  - a follow-up days stepper (1–14);
  - an editable follow-up template textarea.
- Modify: `frontend/src/api/types.ts`: `Mail` type and `ChipKind` + `"followed_up"`. `frontend/src/components/Chip.tsx`: `followed_up: { label: "Followed up", cls: "c-acc" }`.
- Modify: `frontend/src/components/trackerText.ts`: `followed_up: "Followed up"`, `mail_failed: "Email not sent"`.

**Interfaces consumed:** Task 1's `MailOut`, `GET /api/mail`, `POST /api/applications/{id}/mail`, settings fields and `connections.gmail.can_send`.

**MailTracker layout:**
- Segments `Waiting · Followed up · Replied · Problems`, each with a count from `counts`. The default segment is Waiting.
- Cards show company · role, to_addr, and a status line:
  - Waiting: `Sent Dec 11 · follow-up Dec 15`;
  - Followed up: `Followed up Dec 15`;
  - Replied: the snippet + "Open in Gmail";
  - Problems: the error.
- Tapping a card opens `/tracker/{application_id}`.
- When `counts.queued > 0`, a line at the top reads "N waiting to send (weekdays 9–7)". When `mail_enabled` is false, the banner reads "Recruiter emails are off — turn on in Profile → Connections".

- [ ] **Step 1: Write failing vitest tests.**
  - MailTracker:
    - renders the segment counts and switches segments;
    - shows the off banner when `mail_enabled` is false;
    - a Replied card shows the snippet and a Gmail link.
  - JobDetails:
    - Send email is shown for an applied job with an address and no mail, and hidden when mail exists;
    - a 409 shows a toast.
  - ProfileHub:
    - shows "Read only — reconnect to send" when `can_send` is false;
    - the switch PUTs `mail_enabled`.
- [ ] **Step 2:** Run `cd frontend && npx vitest run`. Expected: the new tests fail.
- [ ] **Step 3:** Implement, using the existing card, segment and Sheet styles. No new animation.
- [ ] **Step 4:** Run `npx vitest run` (all pass), then `PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`.
- [ ] **Step 5:** Commit: `feat(mail): Mail tracker, Send email on job details, Gmail send settings`.
