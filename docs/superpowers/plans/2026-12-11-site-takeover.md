# Take Over on Company Sites Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** For "Apply on company site" jobs, the owner opens the company's page in the Mac's Chrome and drives it from the phone (the existing Take over stream). The resume is attached automatically when the site asks for a file. "I submitted it" marks the job Applied.

**Architecture:** This reuses `TakeoverSession` (stream, input relay, idle timeout, registry). A new `SiteTakeover` runner (`backend/jobapp/site_takeover.py`) opens the page in a new persistent Chrome profile `sites`, hands it over, and records the outcome. It does not use the apply queue: there is no adapter, no cap and no automation. The session gains:
- extra allowed hosts and an owner "allow" message;
- resume attaching through Playwright's `filechooser`;
- a `site` mode flag in its state messages.

**Spec:** the owner approved this in chat on 2026-12-11. The text of that approval:
- **Button and stream:** "Apply on company site" jobs get a **Take over** button, which opens the company's page on the Mac and streams it to the phone, as Take over does for Naukri.
- **Nothing automated:** the owner taps and types. The app never clicks or fills anything on company sites, and it never stores what is typed.
- **Separate profile:** a Chrome profile separate from Naukri and LinkedIn. Accounts created on company sites stay signed in.
- **Resume:** when the site asks for a file, the app attaches the resume: the tailored one if the job has one, otherwise the normal PDF.
- **Allowed hosts:** the session starts on the company's site, and the common hiring platforms are allowed (Greenhouse, Lever, SmartRecruiters, iCIMS, SuccessFactors, Taleo, Oracle, Darwinbox…). If the page moves to another website, the stream pauses with "This page left the company site", and an **Allow** button lets that site through for this session.
- **Done:** Done → confirm "I submitted it" → Applied, so the job shows in the Tracker and the recruiter email follows if the posting had an address. Cancel puts the job back in Review.

## Global Constraints
- **Typing privacy:** never log, store or echo what the owner types. Frames are never stored. This is the existing Take over rule.
- **No automation:** the app never clicks, types or submits on a company site. It only navigates to the job's link once at the start, and attaches the resume when the page itself asks for a file.
- **Resume:** `resume_versions.resume_for(session, job.id)`, set byte-for-byte via `FileChooser.set_files(path)`. If the file is missing, publish a notice and attach nothing.
- **Profile:** `BrowserManager.context("sites")`, with pages opened through `browser.open_page(ctx)`. It is a persistent profile at `data/browser/sites`, never shared with naukri, linkedin or workday.
- **Eligibility** — `site_takeover_eligible(app)` is true when all of these hold:
  - status is `matched`;
  - `job.external_kind == "other"`;
  - `job.external_url` is http(s) and not on linkedin.com;
  - `job.invite_kind` is not `form` or `mail`.

  It covers Naukri company-site jobs, LinkedIn non-Easy-Apply jobs, careers and posts.
- **Allowed hosts for a site session:**
  - the job URL's host;
  - its parent domain, when the host has three or more labels and the parent is not a public suffix (`co.in`, `co.uk`, `com.au`, `org.in`, `net.in`, `ac.in`, `gov.in`, `com`, `in`, `org`, `net`);
  - `SITE_ATS_DOMAINS` (subdomains included): `greenhouse.io`, `lever.co`, `smartrecruiters.com`, `icims.com`, `successfactors.com`, `successfactors.eu`, `sapsf.com`, `taleo.net`, `oraclecloud.com`, `darwinbox.in`, `darwinbox.com`, `myworkdayjobs.com`, `myworkday.com`, `ashbyhq.com`, `workable.com`, `bamboohr.com`, `jobvite.com`, `zohorecruit.com`, `zohorecruit.in`, `freshteam.com`, `keka.com`, `phenompeople.com`, `avature.net`, `recruitee.com`, `teamtailor.com`, `personio.de`, `personio.com`;
  - any host the owner allowed in this session (exact host and its subdomains).
- **Protocol additions** (the existing protocol is unchanged for other portals):
  - **server → client:**
    - `state` messages gain `"site": true` for site sessions;
    - an `offhost` state on a site session also carries `"can_allow": true`;
    - new message `{"type":"notice","text":"Resume attached"}` (or `"Resume file not found"`).
  - **client → server:** `{"type":"allow"}`. Accepted only on a site session in state `offhost`: it adds the current page's host, and the state returns to `live`. Ignored otherwise.
- **Popups on a site session:** a popup on a non-allowed host is followed, not closed. It shows as `offhost` with Allow. Other portals keep closing such popups.
- **Statuses:**
  - Start sets `takeover` (not `takeover_queued`: it starts at once) and adds a `takeover_queued` event as today.
  - **Done** → `applied`, plus an event `applied` (source `owner`, detail `Applied on the company site (you confirmed)`), and `mailer.queue_mail(session, app, "auto")`.
  - **Cancel/timeout** → `matched`, plus a `takeover_ended` event (detail = reason).
  - **Server restart** → `_requeue_stale` restores a site take over to `matched`, not `needs_answer`.
- **Limits:** one live take over at a time (existing registry: a second start is 409). The idle timeout is the same 15 minutes.
- **Card field:** `can_takeover` is true for site-eligible jobs too.
- **Commits:**
  - `git commit -m ... -- <paths>`, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - leak-grep `<owner-email>|<owner-phone>|<first-name>|<last-name>` before committing;
  - no push.

## Review Focus
1. **A page that navigates off-site by itself** (an SSO redirect) must stop input until Allow. Test `test_site_offhost_blocks_input_until_allow`.
2. **Allow on a non-site session** must be ignored. Test `test_allow_ignored_for_portal_sessions`.
3. **A file chooser in a popup** (some ATS open the upload in a new window) must also get the resume. Test `test_filechooser_on_followed_popup_gets_resume`.
4. **A goto failure** at the start (DNS, timeout) must still hand the page over, so the owner sees the error, and must not crash or leave the status stuck. Test `test_goto_failure_still_hands_over`.
5. **The phone never opening the stream** must let the abandon grace end the session and return the job to `matched`. Test `test_site_abandon_returns_to_matched`.

---

### Task 1: Site take over (backend + frontend)

**Files:**
- **Modify `backend/jobapp/takeover.py`:**
  - `SITE_ATS_DOMAINS`, `PUBLIC_SUFFIXES`;
  - `site_hosts(url) -> set[str]`;
  - `host_allowed(portal, url, extra=frozenset())`;
  - new `TakeoverSession` kwargs `site: bool=False`, `allowed_hosts: set[str]|None=None`, `resume_path: Path|None=None`;
  - the `allow` input;
  - `filechooser` listeners on the main page and on followed popups;
  - `site` and `can_allow` in state messages;
  - `site_takeover_eligible(app)`.
- **Create `backend/jobapp/site_takeover.py`:** `class SiteTakeover(session_factory, browser, registry)` with `async def run(app_id, sess) -> None`. It:
  1. opens the page;
  2. does `goto` with a 30 s timeout (it never raises);
  3. calls `hand_over`;
  4. records the outcome;
  5. closes the page in `finally`;
  6. calls `registry.drop` and `sess.close(status, reason)`.

  Keep a reference to the task.
- **Modify `backend/jobapp/api/takeover.py` `start`:** branch on `site_takeover_eligible`. Build the session with `site=True`, `portal="sites"`, `allowed_hosts=site_hosts(url)`, `resume_path=resume_for(...)`. Set the status to `takeover`, then start `request.app.state.site_takeover.run(...)` as a task. Done, cancel and stream are unchanged.
- **Modify `backend/jobapp/main.py`:** `app.state.site_takeover = SiteTakeover(...)` (needs the browser; create it always, not only when the scheduler is enabled).
- **Modify `backend/jobapp/apply_queue.py` `_requeue_stale`:** site jobs go to `matched`.
- **Modify `backend/jobapp/api/applications.py`:** `can_takeover` also checks `site_takeover_eligible`.
- **Modify `frontend/src/screens/Takeover.tsx`:**
  - on `offhost` with `can_allow`, show the text "This page left the company site ({host})" and an **Allow** button that sends `{"type":"allow"}`;
  - show a toast for `notice` messages;
  - when `site` is true, Done reads **I submitted it** and opens a confirm sheet: "Mark this job as applied?" with Yes, mark applied / Not yet. Yes POSTs `/done`.
- **Modify `frontend/src/screens/Review.tsx`:** the card menu sheet for an external card with `can_takeover` gets **Take over (remote browser)**, which POSTs start and navigates to `/takeover/{id}`. Reuse the existing JobDetails Take over handler or pattern.
- **Modify `frontend/src/screens/JobDetails.tsx`:** the existing Take over button already shows on `can_takeover`. Make sure it shows for matched external jobs.
- **Tests:**
  - `tests/test_site_takeover.py`, using a headless real browser like the `tests/portals/*/test_*browser.py` fixtures plus fakes;
  - extend `tests/test_takeover.py` and `tests/api/test_takeover*.py`;
  - frontend: `Takeover.test.tsx`, `Review.test.tsx`.

- [ ] **Step 1: Write the failing tests.** The five Review Focus tests, plus:
  - `test_site_hosts_parent_domain_and_public_suffix` (`jobs.vodafone.com` → {`jobs.vodafone.com`, `vodafone.com`}; `careers.tcs.co.in` → includes `tcs.co.in`, never `co.in`);
  - `test_ats_domains_allowed_on_site_session`;
  - `test_done_marks_applied_and_queues_mail`;
  - `test_cancel_returns_to_matched`;
  - `test_restart_restores_site_takeover_to_matched`;
  - `test_eligibility` (matched company-site yes; linkedin.com URL no; form invite no; applied no);
  - `test_filechooser_sets_resume_bytes` (a real headless page with `<input type=file>` clicked through CDP input; assert the input's file name and size match the resume);
  - `test_state_messages_carry_site_and_can_allow`.
  - Frontend:
    - the Allow button sends allow;
    - the notice toast;
    - the "I submitted it" confirm calls done only on Yes;
    - the Review menu shows Take over for an external card with `can_takeover`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `.venv/bin/pytest -q` (all green) and `cd frontend && npx vitest run` (all green), then `cd frontend && PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`.
- [ ] **Step 5:** Commit: `feat(takeover): remote browser for company-site jobs (resume attached, owner confirms submit)`.
