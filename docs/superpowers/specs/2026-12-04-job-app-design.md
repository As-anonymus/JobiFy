# Job App — Design

Date: 2026-12-04
Status: draft, awaiting owner approval
Mockups: `.superpowers/mockups/screens-v1.html` (six iPhone screens, light/dark)

## 1. Intent

A personal job-hunting system for one person (the owner, a Data Scientist in Pune with ~3 years' experience). Applying to jobs on Indian portals is repetitive: finding fresh postings, filling the same screening questions, emailing recruiters, remembering what was sent where. The app does that work on an always-on Mac and puts the owner in control from their iPhone: they set what a good job looks like, then either let it apply on its own or approve each job with one tap, and watch every application's progress in one place.

Success: the owner spends a few minutes a day on their phone, relevant fresh jobs get applied to (with recruiter emails where possible), and they can see at a glance what happened to each application, including recruiter replies.

## 2. Goals

1. **Discover** recent jobs on Naukri and on chosen companies' Workday career sites that match the owner's search profiles.
2. **Apply** fully end to end, either automatically or after one tap of approval, per profile.
3. **Answer screening questions** from a saved, editable answer bank, without an LLM. Unknown questions are asked once on the phone, then saved.
4. **Email recruiters** whose address appears in a posting, from the owner's Gmail, with a per-profile template and the resume attached.
5. **Track** every application's status and history, including recruiter replies (Gmail and Naukri inbox).
6. **Tailor the resume** with an LLM, behind one global on/off switch. This is the only LLM feature.
7. A **rich, easy iPhone UI** that matches the approved mockups.

## 3. Non-goals

- No native iOS app (App Store / TestFlight). It's a home-screen web app (PWA).
- No multi-user support. One owner, one Mac.
- No follow-up emails. The owner explicitly said no.
- No LinkedIn or other portals in v1. The portal layer must make adding them later straightforward (see §7.1).
- No LLM anywhere except resume tailoring: no LLM for question answering, matching, or email writing.
- No paid scraping services (Apify, Bright Data, etc.). Everything except the LLM call is free and open-source.

## 4. Anti-goals (would count as failure even if it "works")

- **Getting the owner's Naukri account banned** through aggressive or bot-like behaviour.
- **Getting the owner's Gmail flagged as spam** through bulk sending.
- **Lying on the resume.** A tailored resume that invents skills, employers, dates or numbers.
- **Silently sending a wrong answer.** Guessing a screening answer the owner never gave, instead of asking.
- **Exposing the app to the public internet.**
- **Bypassing CAPTCHAs or OTP checks.** When a portal challenges, the app stops and tells the owner. It does not try to defeat it.

## 5. Constraints

- **Runs on a Mac that stays on** (`caffeinate`), with Playwright driving a real Chromium using a persistent profile, so logins survive restarts.
- **The phone reaches the Mac only through Tailscale** (free tier). HTTPS comes from `tailscale serve` / MagicDNS certs, which home-screen web push also needs.
- **Login is Google sign-in**, restricted to the owner's single configured Google account. The same Google OAuth grant gives Gmail send and read. The Google Cloud OAuth app must be set to *In production*, because *Testing* refresh tokens expire after 7 days. The owner clicks past the "unverified app" screen once. Setup steps must be documented.
- **Workday** has no usable job-seeker API or MCP. Workday's own MCP/agent tools are for employer tenants. Every company is a separate Workday tenant with its own candidate account and its own form variations.
- **Naukri** has no public API. Automating applications is against Naukri's terms, and the owner accepts that risk. Pacing must be human-like (§7.6).
- **Free/open-source only**, except the LLM API used for tailoring.
- **Node.js is not installed on the Mac.** It's needed to build the frontend (`brew install node`).

## 6. Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| **A. Python throughout.** FastAPI + Python Playwright + SQLite, React PWA frontend | Matches the owner's own skills (Python, FastAPI, Docker), so they can fix broken portal scripts themselves. Python Playwright is as capable as the original. Two languages, and Node is needed at build time. | **Chosen by owner** |
| B. TypeScript throughout (Next.js + Node Playwright) | One language, newest Playwright features first. But it isn't the owner's daily language, which makes fixing scripts harder. | Not chosen |
| Extend an existing auto-apply bot (e.g. AIHawk-style) | They depend on an LLM for every step and mostly target LinkedIn. That conflicts with the LLM-only-for-resume rule. | Ruled out |
| Low-code (n8n + scripts + Appsmith) | Can't deliver the rich mobile UI. | Ruled out |
| Existing Naukri/Workday MCP servers | MCP is for LLM agents, and this app is mostly LLM-free. Paid ones break the free rule. The open-source `naukri-mcp` (Glama listing) can serve as a **reference** for Naukri page flows. | Reference only |

## 7. Design

### 7.1 Architecture

One Python process tree on the Mac:

- **API server (FastAPI).** Serves the built React PWA and a JSON API for it. Handles Google sign-in (session cookie, allow-list of one email).
- **Scheduler/worker** (in-process, e.g. APScheduler, or a separate worker process sharing the DB; builder's call). Runs scans, applies, mail sends, reply checks, each on its own randomized schedule.
- **Portal adapters.** One module per portal behind a common interface:
  - `discover(profile) -> [JobPosting]`
  - `fetch_details(job) -> JobDetail` (description, questions where available, emails)
  - `apply(job, answers, resume_pdf) -> ApplyResult` (success, needs-answer with the question list, or failed with a reason and screenshot)
  - `check_status(application) -> [StatusEvent]` (e.g. "viewed by recruiter")
  - `check_inbox() -> [Message]` (where the portal has one)

  v1 adapters: **Naukri**, **Workday**. Adding a portal means adding an adapter.
- **Browser manager.** A single persistent Chromium context per portal, reused across runs, with one job at a time per portal. Headed is fine, since the Mac is dedicated.
- **Storage.** SQLite (one file). PDFs and failure screenshots go on disk next to it.
- **Secrets** (Google client secret, LLM API key, per-company Workday passwords) are stored in the macOS Keychain (via `keyring`), never in the repo.
- **Notifications.** Web push to the home-screen PWA (iOS 16.4+) for "N jobs need review", "reply received" and "portal needs attention". *(Builder/designer call, added for usability: review mode needs a nudge.)*

### 7.2 Search profiles and matching

The owner can have several profiles. Each profile has:

- **Keywords** (role/skill terms) and **block words**
- **Locations** (multi), **work mode** (remote / hybrid / office, multi), **job type** (full-time / contract, multi)
- **Company type** (Naukri's labels: product, startup, MNC, govt/PSU, etc., multi). For Workday, the owner's list of watched companies acts as the company filter.
- **Experience range**
- **Posted within N days** (default 3)
- **Skip-companies** list
- **Auto-apply** on/off, overridable per portal (default: Naukri follows the toggle, Workday is review)
- **Email template** with placeholders `{role}`, `{company}`, `{matched_skills}`, `{name}`

Matching:

- **Hard filters:** location, work mode, job type, company type, experience, recency, block words, skip-companies. Where the portal supports these as search parameters, push them into the search URL/query.
- **Score:** keyword overlap with the title and description, shown as a percentage on the card. Jobs below a threshold (owner-adjustable, default chosen by builder) are dropped.
- **Dedupe:** the same job across scans, and the same company + role across portals, shows once. If a job matches several profiles, use the highest-scoring profile.

### 7.3 Apply flow and review

Each matched job becomes an application record. Its state is driven by two settings: the profile's auto-apply toggle, and whether every question has an answer.

- **Auto-apply on, all questions answerable:** the job is queued, then applied with pacing.
- **Auto-apply on, unknown question:** the job goes to Review → "Needs answer". It is not skipped.
- **Auto-apply off:** the job goes to Review → "Ready" or "Needs answer".
- **One tap** ("Apply" / "Apply + Mail" / "Save & Apply") completes the whole process on the Mac: the form, the resume upload, and the email if applicable.
- If an apply hits an unexpected form, a login wall, OTP or CAPTCHA, the record becomes **Failed / needs attention** with a reason and a screenshot. No blind retries. If the challenge is portal-wide (login/OTP/CAPTCHA), that portal's adapter **pauses** and the owner is notified. Re-logging in is done on the Mac.
- **Naukri:** questions often appear only after clicking Apply (chatbot-style). The adapter fills from the bank as it goes. On the first unknown question it stops without submitting and marks the job "Needs answer" with that question. On a later attempt it replays with the new answer.
- **Naukri jobs that redirect to the company's site** (owner decision). Detect this at discovery/detail time.
  - **Target is a Workday site:** hand the job to the Workday adapter and apply there, even if that company isn't on the watched list. The company is added to the list automatically, marked "added via Naukri".
  - **Any other site:** the job goes to Review as **"Apply on company site"**, with a link that opens on the phone. The owner applies manually and can mark it Applied with one tap. If the posting has an email address, the recruiter email still follows the normal mail rules.
  - These jobs carry an `external` flag. The Tracker shows the portal as "Naukri → Workday" or "Naukri → company site".
- **Workday:** the first application to a company creates the candidate account with the owner's email and a generated password stored in Keychain. Any email-verification link is read from Gmail automatically. If sign-up hits a CAPTCHA, the job becomes needs-attention. *(My call.)* Discovery uses each tenant's public jobs JSON endpoint (`…myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs`), not HTML scraping.

### 7.4 Answer bank (no LLM)

- **Each entry:** a canonical question label, an answer, alias keywords/phrases, an optional answer type (text / number / yes-no / choice), and a usage count.
- **Matching a portal question:** normalize the text, then use alias/keyword hits plus fuzzy similarity (e.g. `rapidfuzz`). Above a confidence threshold → use the entry. Below it → the question is unknown and goes to the owner.
- **Dropdowns and radio buttons:** map the saved answer to the closest option. If no option is close, treat the question as unknown.
- **Answering a new question on the phone** creates a new entry, using the question text as an alias.
- **Editable on the "Answer bank" screen** (search, edit, delete, add aliases). Edits apply only to future applications.
- **Sensitive values** (CTC) are masked in lists and revealed on tap.
- **Seeded on first run** with common Indian-portal questions (notice period, current/expected CTC, total experience, years per skill, relocation, work authorization, current location). Answers are blank, so the first applications will ask.

### 7.5 Recruiter emails and reply tracking

- **Finding addresses:** extract emails from the job description with a regex. Skip `noreply`/`no-reply`, image-only text and obvious portal addresses.
- **Sending:** use the Gmail API from the owner's account. The body is the profile's template, filled in. The attachment is the normal resume, or the tailored one if the tailor is on. The subject follows a builder-chosen pattern (e.g. "Application: {role} — {name}").
- **Sender name (owner decision 2026-12-05):** the From display name, the `{name}` in the subject and the sign-off all use the owner's full name with normal capitals, taken from the answer bank's First name + Last name. Never the Gmail username or the email's local part. Mail is not sent while those entries are blank.
- **Same toggle as applying:** auto when auto-apply is on, otherwise part of the one-tap "Apply + Mail".
- **Daily mail cap** (default 15). Never email the same address twice within 30 days, and never email about the same company + role twice.
- **No follow-ups.**
- **Replies:** store each sent message's Gmail `threadId`. Poll on a randomized ~5–10 min schedule.
  - A new message in the thread from someone other than the owner → status **Replied**, showing the first line and an "Open in Gmail" deep link.
  - A new inbound mail in a different thread from the same company domain as an open application → **Replied (probable)**, which the owner confirms or dismisses.
- **Naukri inbox:** recruiter messages are checked by the Naukri adapter on its own schedule. A match → **Replied**.

### 7.6 Pacing and safety

Every value below is owner-editable from the phone (Settings → Pacing). Scan, gap and cap settings are kept **separately for each portal**: Naukri and Workday each have their own set, and future portals get one too. The defaults are the same for both portals:

| Setting | Scope | Default |
|---|---|---|
| Scan interval (random range) | per portal | 15–25 min |
| Gap between applications (random range) | per portal | 45–180 s |
| Daily apply cap | per portal | 25 |
| Active hours | per portal | 9 am–9 pm; nothing runs outside them |
| Daily mail cap | global (one Gmail) | 15 |
| Posted within N days | per profile (§7.2) | 3 |

For Workday, "per portal" means one shared budget across all watched companies, with requests to any single company spaced out further (builder's call).

A **Pause** button on Home stops all automation immediately.

Use realistic browser behaviour: a real persistent Chromium profile, normal viewport, human-ish delays between field fills. Do **not** use fingerprint spoofing, CAPTCHA solvers or stealth plugins aimed at defeating detection (§4).

### 7.7 Resume and tailoring (the only LLM feature)

- **Master resume:** at build time, the owner's `Resume_Person.pdf` is converted into structured data (header, impact strip, summary, skill groups, experience with bullets, projects with bullets, education). The owner verifies it on first run.
- **Template:** an HTML/CSS template that reproduces the current resume's layout (navy headings, blue accents, impact strip, one page). PDFs are rendered with Playwright's `page.pdf()`.
- **Global "Tailor resume" switch** in Settings:
  - **Off:** every Workday application and recruiter email uses the owner's **original PDF, byte-for-byte**.
  - **On:** every Workday application and recruiter email, for every profile, uses a resume tailored to that posting.
- **Naukri is never tailored** (owner decision). A Naukri apply sends the resume on the owner's Naukri profile, and there's no upload per application. The owner confirmed the profile resume is the same file as `Resume_Person.pdf`. The app never changes the Naukri profile resume. The Naukri adapter's `apply` ignores `resume_pdf`. Naukri cards never show "Resume tailored ✓". A recruiter email sent for a Naukri job is still tailored when the switch is on.
- **"Tailor for this job" button** on each Review card, usable even when the switch is off. *(My call; the owner didn't object.)*
- **What the LLM may change:** the summary wording, the order of skills within groups, and the order and wording of bullets. The output is structured JSON, not free text.
- **Validation** after each LLM call; reject and fall back to the normal resume if any check fails:
  - companies, titles, dates, education and every number are unchanged
  - every skill in the output already exists in the master
  - the result fits on one page (drop the lowest-ranked bullets until it does)
- **Model:** Claude API, smallest current model (Haiku class). Settings shows a running cost for the month. An API key in Keychain is required only when the switch is on.
- **Cards** show "Resume tailored ✓", and the PDF can be previewed before applying.

### 7.8 Tracker

**Statuses:** Matched · Needs review · Applying · Applied · Mail sent · Viewed · Replied · Replied (probable) · Interview · Rejected · Offer · Failed.

- Applied, Mail sent, Viewed and Replied are **chips that coexist** on a card.
- Interview, Rejected and Offer are set by the owner.
- Each application has a **timeline** of events with timestamps and sources (Naukri, Workday, Gmail).
- The list supports search and filter chips (All / Replied / Interview / Failed).

### 7.9 UI

Follow `.superpowers/mockups/screens-v1.html`:

- **Five tabs:** Home · Review · Tracker · Profiles · More (Answer bank, Settings, Connections, Workday companies).
- **Theme follows the iPhone's system setting:** light = "A · Clean light", dark = "B · Rich dark".
- **Installable PWA** (manifest, icons, standalone display) that works well on iPhone Safari's home screen.
- **Home** shows today's counts, the Mac worker status (online, next scan, caps) with Pause, and a "Needs you" list.
- **Pacing** has a Naukri / Workday switch at the top, unlike the mockup, which shows a single block. Home shows today's cap usage for each portal.
- **Settings** includes the Workday company list (add by careers-site URL) and connection status (Google, Naukri login health, Workday tenants).

### 7.10 Build order (each phase usable on its own)

0. *(Note: phase 2 flags redirecting jobs. Phase 5 adds the Naukri → Workday handoff.)*
1. **Foundation:** repo, FastAPI + SQLite, Google sign-in, PWA shell with the five tabs, Tailscale/HTTPS setup doc, Profiles CRUD.
2. **Naukri discovery + matching + Review/Tracker** (no applying yet).
3. **Naukri apply + answer bank + auto/review modes + pacing + Pause + failure handling.**
4. **Gmail:** recruiter emails, reply tracking, Naukri inbox check, push notifications.
5. **Workday:** company list, JSON discovery, account creation, apply.
6. **Resume:** structured master, template, tailor switch, validation, cost meter.

## 8. Decided by the owner

- iPhone access to a Mac-hosted app; the Mac is always on, running Playwright.
- Portals: Naukri and Workday, others later.
- Matching on location, role keywords, company type, work mode and job type; recent postings only.
- Per-profile auto-apply toggle vs one-tap review, and one tap completes everything.
- Unknown questions are asked on the phone and saved; the saved answers stay editable.
- Recruiter emails for addresses found in postings, with resume-based content. No follow-ups.
- Reply tracking shown in application status.
- Global tailor switch: on = tailor for every role, off = normal resume. It applies to Workday applications and recruiter emails. Naukri always uses the profile resume, which is the same as `Resume_Person.pdf`.
- Naukri jobs that redirect: if the target is Workday, the Workday adapter applies; otherwise the job is "Apply on company site" in Review, and the recruiter email is still sent if an address exists.
- LLM only for resume tailoring; everything else free/open-source.
- Google credentials for authentication.
- Approach A (Python throughout) and the mockups as shown.

## 9. My calls (owner can override)

- Tailscale for phone access, and a PWA instead of a native app
- Multiple search profiles, each with its own email template
- The defaults for pacing, caps, active hours and recency
- Workday defaults to review mode, and Workday accounts are created automatically
- The "Tailor for this job" per-card button
- Claude's smallest model for tailoring, plus a monthly cost display
- Web push notifications
- Reading the Naukri inbox for replies, and probable-reply matching by company domain
- Theme follows the iPhone's system setting

## 10. Left to the builder

- Library choices within the approach (APScheduler vs a separate worker, ORM vs raw SQL, React UI kit/styling, state management).
- DB schema details, API shapes, file layout, test strategy.
- Exact Naukri selectors and flows. Use `naukri-mcp` as a reference, expect breakage, and isolate selectors so they're easy to fix.
- The score threshold, the fuzzy-match confidence threshold, and the email subject pattern.
- How the Mac process is kept alive (launchd plist recommended).
