# Job App

A personal job-search assistant that runs on your own Mac. It finds jobs that match your search
profiles, lines them up for review, applies to the ones you approve (or applies automatically when
it already knows every answer), and tracks everything afterwards. You use it from a phone-friendly
web app (a PWA), at home or over Tailscale.

## What it does

- **Finds jobs** on Naukri (search, recommendations, invites), LinkedIn and company careers pages
  (through Apify), and Workday career sites. It scores each one against your keywords and drops
  those outside your filters: location, work mode, experience, pay, company type and blocked words.
- **Review**: a swipe-style list of new matches, with filters, a match score, company ratings and
  tags (Fortune 500, MNC, startup, agency…), and one-tap Apply or Skip.
- **Applies** in your own Chrome window: Naukri's chatbot questions, LinkedIn Easy Apply and
  Workday forms. It uses an **answer bank** you build up, so each question is asked only once.
  Unknown questions go to *Needs answer*, and nothing is ever guessed.
- **Take over**: when a form gets stuck, you finish it yourself from your phone through a live
  view of the browser.
- **Tracker**: the applied, interview, offer and rejected pipeline, with a timeline per job,
  interview dates, analytics and push notifications.
- **Recruiter mail** (optional, through your Gmail): sends a short note with your resume to the
  recruiter address in a posting, and follow-ups, within daily limits.
- **Resume versions** and optional AI tailoring for Workday and mail, plus a built-in help guide
  with an "ask" chat.

## Built with

Python 3.13 · FastAPI · SQLAlchemy/SQLite · APScheduler · Playwright (driving your installed
Chrome) · React + Vite + TanStack Query (PWA) · Vitest · pytest.

## Run it

Full step-by-step setup (Python with `uv`, Node, building the frontend, Google sign-in, secrets in
the macOS Keychain, the launchd agent, Tailscale): **[docs/setup.md](docs/setup.md)**.

Short version:

```
uv sync
cd frontend && npm ci && npm run build && cd ..
JOBAPP_OWNER_EMAIL=you@example.com .venv/bin/python -m jobapp serve   # http://127.0.0.1:8000
```

Put your resume in `data/resume/` (as `resume.pdf`, or as the only PDF there). The `data/`
folder holds your database, browser profiles (your portal logins) and logs. It is git-ignored:
never commit or share it.

## Tests

```
.venv/bin/pytest -q
cd frontend && npx vitest run
```

## Design choices worth knowing

- **Single owner, local only.** The server listens on 127.0.0.1, and every API needs the owner's
  Google sign-in.
- **Secrets stay in the macOS Keychain**: API keys and the Gmail token. They are never written to
  files or logs.
- **Behaves like a person, not a bot.** It uses your real Chrome profile and paces itself (gaps
  between applications, daily caps, active hours, pause). It does no fingerprint spoofing and no
  CAPTCHA or OTP solving. On a challenge it stops and asks you.
- **Your resume is uploaded byte-for-byte.** No AI writes your screening answers.

## Disclaimer

This is a personal project. Automated use may be against the terms of service of some job portals
(LinkedIn, for example, prohibits automated activity). You are responsible for how you use it on
your own accounts.
