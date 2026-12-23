# JobiFy

**Version 1.27.0** · [Changelog](CHANGELOG.md) · [Releases](https://github.com/As-anonymus/JobiFy/releases)

**[Download JobiFy for Mac or Windows](https://github.com/As-anonymus/JobiFy/releases/tag/installer)**

[![Watch the JobiFy film (41 seconds)](https://github.com/As-anonymus/JobiFy/raw/main/docs/media/jobify-film.jpg)](https://cdn.jsdelivr.net/gh/As-anonymus/JobiFy@89ebf96/docs/media/jobify-film.mp4)

**Your own job-search assistant that runs on your Mac.** JobiFy finds jobs that match your search
profiles, lines them up for you to review, applies to the ones you approve (or applies by itself when
it already knows every answer), and tracks everything afterwards. You use it from a phone-friendly web
app (a PWA), at home or anywhere over Tailscale.

> Single owner, local only: the server listens on `127.0.0.1`, every API needs your Google sign-in,
> and all secrets live in the macOS Keychain.

---

## About

Job hunting means the same work every day: search several sites, read dozens of postings, fill the
same form questions again and again, and keep track of where you applied. JobiFy does the repetitive
part for you and leaves the decisions to you.

| Area | What JobiFy does |
|---|---|
| **Finding jobs** | Scans **Naukri** (search, recommendations, invites), **LinkedIn** jobs and posts and company **careers** pages and **Indeed** (through Apify), **Workday** career sites, **Greenhouse** job boards, and your **Instahyre** matching feed. Each job is scored against your keywords and filtered by location, work mode, experience, pay, company type, posting age and blocked words. |
| **Review** | A swipe-style list of new matches with filters, sorting (best match / newest), a match score, company ratings and tags (Fortune 500, MNC, startup, agency…), and one-tap **Apply** or **Skip**. |
| **Applying** | Works in your own Chrome: Naukri's chatbot questions, LinkedIn Easy Apply, Workday forms (account creation and email verification included) and Greenhouse forms (email security code included). |
| **Answer bank** | Every question you answer is remembered, so it is asked only once. Unknown questions go to *Needs answer*; nothing is ever guessed. |
| **Take over** | When a form gets stuck (a CAPTCHA, an odd question), you finish it yourself from your phone through a live view of the browser. |
| **Tracker** | Applied → interview → offer / rejected pipeline, a timeline per job, interview dates, analytics and push notifications. |
| **Recruiter mail** *(optional)* | Sends a short note with your resume to the recruiter address in a posting, plus follow-ups, through your Gmail, within daily limits. |
| **Extras** | Resume versions, optional AI resume tailoring, a "Today" funnel per source, *Queue all*, a stuck-source warning, and a built-in help guide with an *Ask* chat. |

### How it works

```
 Job sources ─► Scanner ─► Matching & filters ─► Review (you) ─► Apply queue ─► Robots
 Naukri, LinkedIn,         score, dedupe,          Apply / Skip    daily caps,    Naukri, Easy Apply,
 careers, Workday,         posting age             or Auto         gaps, hours    Workday, Greenhouse
 Greenhouse                                                                          │
                               Tracker ◄── answers saved to the answer bank ◄─────────┘
```

### Built with

Python 3.13 · FastAPI · SQLAlchemy / SQLite · APScheduler · Playwright (driving your installed Chrome)
· React + Vite + TanStack Query (PWA) · Vitest · pytest.

### Design choices

- **Behaves like a person, not a bot.** It uses your real Chrome profiles and paces itself: gaps
  between applications, daily caps, active hours and a pause switch. No fingerprint spoofing, no
  CAPTCHA or OTP solving: on a challenge it stops and hands the page to you.
- **Your words only.** Your resume is uploaded byte-for-byte. No AI writes screening answers or
  cover letters; answers come from your answer bank.
- **Your data stays on your Mac.** The `data/` folder (database, browser profiles, logs, resume) is
  git-ignored. Secrets (Google client secret, session key, Apify token, AI key, Gmail token, Workday
  passwords) live only in the macOS Keychain and are never logged.

---

## Setup guide

The full step-by-step guide, with troubleshooting, is in **[docs/setup.md](docs/setup.md)**. The
outline below covers everything in order.

### 1. Requirements

- A Mac (Apple Silicon) with **Python 3.13** and **Google Chrome**. **On Windows 10/11**, follow
  [docs/windows.md](docs/windows.md) instead of steps 2–9 (PowerShell scripts, a startup task instead of launchd).
- **Node 22 LTS** (only to build the phone app).
- A **Google account** (sign-in, and optionally Gmail).
- Optional: **Tailscale** (phone access away from home), an **Apify** account (LinkedIn, Indeed and careers
  sources; the free tier is enough), an **AI API key** (resume tailoring and the help chat).

### 2. Get the code and install

```bash
git clone https://github.com/As-anonymus/JobiFy.git
cd JobiFy
python3 -m pip install --user uv
~/Library/Python/3.13/bin/uv sync          # add --native-tls behind a corporate proxy
```

Do **not** run `playwright install`: JobiFy drives your installed Chrome.

### 3. Build the phone app

```bash
cd frontend
npm ci
npm run build
cd ..
```

Behind a corporate proxy, prefix the npm commands with `NODE_OPTIONS=--use-system-ca`.

### 4. Google sign-in

In [Google Cloud Console](https://console.cloud.google.com): create a project, set up an
**External** OAuth consent screen (Testing mode with yourself as a test user is fine), then create an
**OAuth client ID** of type *Web application* with these redirect URIs:

- `http://127.0.0.1:8000/auth/callback`
- `https://<mac>.<tailnet>.ts.net/auth/callback` if you use Tailscale

For **Gmail** (Workday verification links, Greenhouse security codes, recruiter mail), also enable
the Gmail API, add the `gmail.readonly` scope (and `gmail.send` for recruiter mail), and add the
matching `/auth/gmail/callback` redirect URIs. Details: [docs/setup.md §4](docs/setup.md).

### 5. Secrets (macOS Keychain)

```bash
scripts/set-secret.sh google_client_secret     # paste the OAuth client secret
scripts/set-secret.sh session_secret           # paste the output of: openssl rand -hex 32
```

The Apify token and AI key are added later in the app (**Profile → Connections**) and also go to
the Keychain.

### 6. Your resume

Put your resume in `data/resume/` as `resume.pdf` (or as the only PDF there).

### 7. Log in to the job sites

Easiest: once the app is running, tap **Sign in** on Home or under Profile › Job sites; the login page shows on
your phone and closes when you are in. Or, on the Mac before starting the app, run one of these (each opens a
Chrome window; log in yourself, OTP included; it closes when you are in).

```bash
.venv/bin/python -m jobapp.portals.naukri.login
.venv/bin/python -m jobapp.portals.linkedin.login     # only for LinkedIn Easy Apply
.venv/bin/python -m jobapp.portals.instahyre.login    # only for Instahyre
```

Workday accounts are created by the app on each company's site; Greenhouse needs no account.

**Optional: local AI.** For free, private email drafts and answer-bank matching, JobiFy can use
[Ollama](https://ollama.com) (it serves on 127.0.0.1 only) with a small writing model and an embedding model
(about 3.6 GB together). One script installs Ollama (it asks first) and downloads both:

```bash
scripts/setup-local-ai.sh
```

Or install Ollama yourself, switch Profile › Email & AI to **Local** and tap **Download models**: the app has Ollama
fetch them and shows the progress.

With Gmail connected, the local model also sorts emails about your applications (interview, test, rejection, offer) for you to confirm on Home. Without Ollama the app works as before (online AI, wording-only matching).

### 8. Run it

Quick test run:

```bash
JOBAPP_OWNER_EMAIL=you@gmail.com JOBAPP_GOOGLE_CLIENT_ID=<client-id> .venv/bin/python -m jobapp serve
# open http://127.0.0.1:8000 and sign in with the same Google account
```

As a background service that starts at login and restarts itself:

```bash
scripts/install-agent.sh you@gmail.com https://<mac>.<tailnet>.ts.net <google-client-id>
launchctl load ~/Library/LaunchAgents/com.jobapp.server.plist
tail -f data/logs/server.out.log data/logs/server.err.log
```

| Setting | Meaning |
|---|---|
| `JOBAPP_OWNER_EMAIL` | The only Google account allowed to sign in. |
| `JOBAPP_GOOGLE_CLIENT_ID` | OAuth client ID from step 4. |
| `JOBAPP_PUBLIC_BASE_URL` | `http://127.0.0.1:8000` (default) or your Tailscale URL. |

### Updating

From 1.10.0 on, update from the app: **Profile › App updates › Update & restart** (a dot on the Profile tab
says when one is ready). It backs up your data, holds new applications, rebuilds, restarts, and goes back to the
previous version by itself if the new one doesn't start. It needs a `git clone` install running as the
background service, with no local edits.

By hand (and once, to get to 1.10.0):

```bash
git pull && scripts/update.sh
```

### 9. Phone access (optional)

Install Tailscale on the Mac and the phone, turn on MagicDNS and HTTPS in the Tailscale admin
console, then run `tailscale serve --bg 8000`. Open the `https://<mac>.<tailnet>.ts.net` URL in
Safari, sign in, and tap **Share → Add to Home Screen**. No admin rights on the Mac? See the
user-only Tailscale setup in [docs/setup.md §3b](docs/setup.md).

### 10. First steps in the app

1. **Profile → Search profiles**: add keywords, locations, experience, minimum score and posting age.
   Each robot (Naukri, Workday, Greenhouse) can be *Auto* or *Review*; Greenhouse starts in Review.
2. **Profile → Answers**: fill in the common answers (notice period, CTC, experience, location…).
3. **Profile → Connections**: connect Gmail, and add the Apify token and AI key if you use them.
4. **Profile → Workday companies / Greenhouse companies**: add company career sites or boards (they
   are also added automatically when a job links to one).
5. **Profile → Pacing**: daily caps, gaps between applications and active hours per source.
6. Open **Review**, check the matches, and tap **Apply**.

Keep the Mac plugged in and awake (System Settings → Energy → prevent automatic sleeping).

### Before your first Workday application

The Workday robot only uses answers you saved; it never guesses. Anything missing sends the job to
**Review → Needs answer**, so filling these in first saves several stops. Open **Profile → Answers**
and fill in:

**About you**
- [ ] **First name**, **Last name**
- [ ] **Phone number**: the number only, without the country code (for example `9876543210`)
- [ ] **Country phone code**: as Workday lists it, for example `India (+91)`
- [ ] **Country**: for example `India`. Greenhouse forms use it too, for the phone's country.
- [ ] **Address line 1**, **City**, **State** (for example `Maharashtra`), **Postal code**
- [ ] **LinkedIn URL**

**Your job**
- [ ] **Notice period** (for example `30 days`)
- [ ] **Current CTC** and **Expected CTC**: numbers only, no commas or words (for example `1800000`)
- [ ] **Total experience (years)**: a number (for example `6`)
- [ ] **Current location**, **Willing to relocate**, **Authorised to work in India**

**Education and source**
- [ ] **Degree** (for example `Bachelor's Degree`) and **Field of study** (for example `Computer Science`)
- [ ] **How did you hear about us** (for example `LinkedIn`)

Two answers come pre-filled: phone device type is **Mobile**, and "Have you worked here before?" is
**No**. Change them in the same list if they don't fit you.

Also check:
- [ ] **Gmail is connected** (Profile → Connections). Workday sends a link to confirm each new account,
  and the robot reads it from your inbox. It creates one account per company and keeps the password
  in your Mac's Keychain.
- [ ] **Your resume is in `data/resume/`** (step 6). It is uploaded to every application exactly as it is.

**Tips**
- For a pick-from-a-list question, write your answer the way the form's option reads. If it doesn't
  match any option, the robot asks you instead of picking one.
- The first Workday form will also ask things that differ by company, such as screening questions
  and the voluntary gender, ethnicity, veteran and disability questions. Answer them once in
  *Needs answer*; they are saved and reused for later jobs.

---

## Tests

```bash
.venv/bin/pytest -q
cd frontend && npx vitest run
```

## Project layout

```
backend/jobapp/      FastAPI app, scanner, matching, apply queue, take over, mail
  portals/           naukri, linkedin, workday, greenhouse, apify_sources
  api/               REST endpoints (owner-only)
frontend/            React PWA (Vite)
tests/               pytest suite and saved page fixtures
scripts/  ops/       Keychain helper and launchd templates
docs/                setup guide, designs and plans
```

## Disclaimer

This is a personal project. Automated use may be against the terms of service of some job sites
(LinkedIn, for example, prohibits automated activity). You are responsible for how you use it with
your own accounts.

## Versions and changelog

JobiFy uses [Semantic Versioning](https://semver.org/). Each release has a Git tag (`v0.6.1`) and a
GitHub release, and [CHANGELOG.md](CHANGELOG.md) lists what changed in each version. The version
number lives in `pyproject.toml` (backend) and `frontend/package.json` (app); both are bumped together.

To make a release:

1. Move the notes under **Unreleased** in `CHANGELOG.md` into a new version section with today's date.
2. Set the same version in `pyproject.toml`, `frontend/package.json` and `frontend/package-lock.json`.
3. Commit, then tag and push: `git tag -a v0.7.0 -m "v0.7.0" && git push origin main --tags`.

## License

[MIT](LICENSE)
