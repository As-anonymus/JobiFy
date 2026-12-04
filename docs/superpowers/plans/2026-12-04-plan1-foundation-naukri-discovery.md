# Plan 1 — Foundation + Naukri Discovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Mac-hosted app the owner opens on their iPhone over Tailscale, signed in with Google, that scans Naukri on a randomized schedule, matches jobs against editable search profiles, and shows them in Review, Tracker, Home, Profiles and Settings screens. No automated applying yet: the owner can skip a job, open it, or tap "Mark applied".

**Architecture:** Everything runs in one Python process on the Mac:
- **FastAPI** serves the JSON API and the built React PWA.
- **APScheduler** runs per-portal scans inside the same event loop.
- **Python Playwright** drives a persistent, logged-in Chromium profile and reads Naukri's own search JSON from network responses.
- **SQLite**, through SQLAlchemy 2.0 (sync sessions), stores everything.
- **Tailscale `serve`** terminates HTTPS and proxies to `127.0.0.1:8000`.

**Tech Stack:**
- Python 3.13, uv, FastAPI, Uvicorn, SQLAlchemy 2, pydantic-settings, Authlib (Google OIDC), APScheduler 3.x, Playwright (Python), keyring
- pytest, pytest-asyncio, time-machine
- React 18 + TypeScript + Vite, react-router-dom, @tanstack/react-query, vite-plugin-pwa, vitest + @testing-library/react

**Spec:** `docs/superpowers/specs/2026-12-04-job-app-design.md`. Mockups: `.superpowers/mockups/screens-v1.html`.

**Later plans** (written after this one ships):
- Plan 2: Naukri apply + answer bank + auto/review modes + caps/gaps
- Plan 3: Gmail emails + reply tracking + Naukri inbox + push
- Plan 4: Workday (with the Naukri → Workday handoff)
- Plan 5: Resume template + tailor

## Global Constraints

- **Runtime:** Python 3.13 (installed: 3.13.15) on an Apple M3 Mac. `uv`, `node` and `tailscale` are not installed yet; tasks below install them with Homebrew.
- **Network:** the server binds **only `127.0.0.1:8000`**. The phone reaches it through `tailscale serve` (HTTPS). Never bind `0.0.0.0`.
- **Access:** single owner. Only `JOBAPP_OWNER_EMAIL` may sign in; every `/api/*` route requires the owner session.
- **Secrets** (Google client secret, session secret) come from the macOS Keychain via `keyring` (service `jobapp`), with env vars as a fallback for tests. Never write secrets to the repo.
- **Cost:** free/open-source only. No paid scraping services. No LLM anywhere in this plan.
- **Anti-detection:** no fingerprint spoofing, stealth plugins or CAPTCHA/OTP solving. On a login wall or challenge, stop the portal and report.
- **Pacing defaults, per portal, owner-editable:**

  | Setting | Default |
  |---|---|
  | Scan interval | random 15–25 min |
  | Gap between applications | 45–180 s |
  | Daily apply cap | 25 |
  | Active hours | 09:00–21:00 |

- **Global settings:** daily mail cap 15 (stored now, enforced in Plan 3). Tailor switch off (Plan 5).
- **Profile defaults:** posted within 3 days. Auto-apply off. Workday portal override = review.
- **Timezone:** all "today" and active-hours logic uses `Asia/Kolkata`. Timestamps are stored as UTC-aware datetimes.
- **UI** follows the mockups:
  - Five tabs: Home · Review · Tracker · Profiles · More.
  - Theme follows `prefers-color-scheme` (light = "A · Clean light", dark = "B · Rich dark"; colours from the mockup CSS variables).
  - Installable PWA (standalone display).
- **Commits:** git is initialised in Task 1. Commit at the end of each task.

## Review Focus

1. **The Naukri session expires mid-scan.** The scan stops cleanly, the portal is marked `needs_login`, Home shows it, and scans don't retry in a loop until the owner re-logs in. → Task 8 (`test_login_wall_raises_needs_login`), Task 9 (`test_needs_login_pauses_portal`).
2. **The shape of Naukri's JSON drifts** (a missing or renamed field on some items). Bad items are skipped and counted, and the rest of the scan still lands. → Task 5 (`test_malformed_items_are_skipped`).
3. **A job is seen again.** Re-seen postings, or a skipped job reappearing in a later scan, or the same role cross-posted, never resurface as a new card. → Task 7 (`test_skipped_job_not_resurfaced`, `test_same_company_title_within_30_days_is_duplicate`).
4. **A non-owner Google account signs in.** It gets 403 with no session. A missing or expired session on `/api/*` gets 401, and the PWA redirects to login. → Task 3.
5. **A profile is deleted while its applications exist.** Applications and the tracker history survive, and the profile no longer drives scans. → Task 4 (`test_delete_archives_and_keeps_applications`).

---

## File Structure

```
job_app/
  pyproject.toml                     uv project, deps, pytest config (pythonpath=backend)
  .gitignore                         .venv, data/, .superpowers/, frontend/node_modules, frontend/dist
  docs/setup.md                      Google OAuth, Keychain, Tailscale, Naukri login, launchd
  ops/com.jobapp.server.plist        launchd agent (Task 15)
  backend/jobapp/
    __init__.py
    __main__.py                      `python -m jobapp serve`
    config.py                        Settings (pydantic-settings) + secret lookup
    db.py                            engine, SessionLocal, Base, init_db, get_session
    models.py                        ORM: Profile, Job, Application, ApplicationEvent,
                                     PortalSettings, PortalState, AppSettings
    timeutil.py                      now_utc(), local_tz, local_today_bounds()
    auth.py                          Google OIDC routes + require_owner dependency
    main.py                          create_app(): middleware, routers, static PWA, lifespan
    api/profiles.py                  profile CRUD
    api/applications.py              review, tracker, detail, skip, mark-applied, set-status
    api/home.py                      home summary
    api/settings.py                  portal pacing, app settings, pause/resume, scan-now
    api/schemas.py                   all Pydantic request/response models
    matching.py                      ProfileSpec, MatchResult, evaluate()
    ingest.py                        dedupe_key(), select_new_matches(), store_match()
    pacing.py                        next_scan_delay(), is_active(), seconds_until_active()
    scanner.py                       ScanScheduler (APScheduler wrapper), run_scan()
    chips.py                         chips_for(events)
    browser.py                       BrowserManager (persistent contexts)
    portals/base.py                  JobPosting, JobDetail, PortalAdapter, errors, external_kind()
    portals/text.py                  extract_emails(), parse_exp_range(), parse_work_mode()
    portals/naukri/parse.py          parse_search_response(), parse_job_detail()
    portals/naukri/filters.py        build_search_url() + param id constants
    portals/naukri/adapter.py        NaukriAdapter
    portals/naukri/login.py          `python -m jobapp.portals.naukri.login`
    portals/naukri/probe.py          `python -m jobapp.portals.naukri.probe`
  tests/                             mirrors backend modules; fixtures/naukri/*.json
  frontend/                          Vite React-TS PWA (Tasks 11–14)
    src/api/client.ts, src/api/types.ts
    src/theme.css, src/App.tsx, src/components/*, src/screens/*
```

---

### Task 1: Project scaffold, config, DB, health endpoint

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `backend/jobapp/{__init__,config,db,timeutil,main}.py`, `tests/conftest.py`, `tests/test_health.py`

**Interfaces:**
- Produces:
  - `config.Settings` (env prefix `JOBAPP_`). Fields:
    - `owner_email: str`
    - `data_dir: Path = Path("data")`
    - `public_base_url: str = "http://127.0.0.1:8000"`
    - `timezone: str = "Asia/Kolkata"`
    - `google_client_id: str = ""`
    - `frontend_dist: Path = Path("frontend/dist")`
    - `scheduler_enabled: bool = True`
  - `config.get_settings() -> Settings` (lru_cached)
  - `config.get_secret(name: str) -> str`: tries `keyring.get_password("jobapp", name)`, then env `JOBAPP_<NAME upper>`, else raises `RuntimeError`
  - `db.Base`, `db.make_engine(url: str)`, `db.init_db(engine)`, `db.get_session()` (FastAPI dependency yielding a `Session`)
  - `timeutil.now_utc() -> datetime`, `timeutil.local_tz() -> ZoneInfo`, `timeutil.local_day_bounds(now: datetime) -> tuple[datetime, datetime]` (UTC-aware)
  - `main.create_app(settings: Settings | None = None, engine=None) -> FastAPI`
  - `GET /api/health -> {"ok": true}`, public
  - `tests/conftest.py` fixtures:
    - `settings` (tmp `data_dir`, `owner_email="owner@example.com"`, `scheduler_enabled=False`)
    - `engine` (in-memory SQLite with `StaticPool`)
    - `session`
    - `client` (unauthenticated `TestClient`)

- [ ] **Step 1: Install tooling and initialise the repo**

```bash
brew install uv
cd /Users/owner/Downloads/job_app && git init
```

Write `pyproject.toml`:
- Runtime deps: `fastapi`, `uvicorn[standard]`, `sqlalchemy>=2`, `pydantic-settings`, `authlib`, `itsdangerous`, `httpx`, `apscheduler>=3.10,<4`, `playwright`, `keyring`
- Dev group: `pytest`, `pytest-asyncio`, `time-machine`
- `[tool.pytest.ini_options]`: `pythonpath = ["backend"]`, `asyncio_mode = "auto"`

`.gitignore` must contain `.venv/`, `data/`, `.superpowers/`, `frontend/node_modules/`, `frontend/dist/`, `__pycache__/`.

Run: `uv sync && uv run playwright install chromium`
Expected: both exit 0.

- [ ] **Step 2: Write the failing test** in `tests/test_health.py`

```python
def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

def test_local_day_bounds_uses_kolkata():
    from datetime import datetime, timezone
    from jobapp.timeutil import local_day_bounds
    start, end = local_day_bounds(datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc))  # 01:30 IST on Dec 5
    assert start == datetime(2026, 12, 4, 18, 30, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 5, 18, 30, tzinfo=timezone.utc)
```

- [ ] **Step 3: Run it to confirm it fails**

Run: `uv run pytest tests/test_health.py -v`
Expected: FAIL (`ModuleNotFoundError: jobapp`)

- [ ] **Step 4: Implement `config.py`, `db.py`, `timeutil.py` and `main.create_app` with the health route**

The SQLite file lives at `{data_dir}/jobapp.db`. Create `data_dir` if it is missing.

- [ ] **Step 5: Run the tests**

Run: `uv run pytest -v`
Expected: PASS

- [ ] **Step 6: Commit** (the spec doc is included)

```bash
git add -A && git commit -m "chore: scaffold backend, config, db, health endpoint"
```

---

### Task 2: Data model

**Files:**
- Modify: `backend/jobapp/models.py` (create)
- Test: `tests/test_models.py`

**Interfaces:**
- Consumes: `db.Base`
- Produces ORM classes. JSON list columns use SQLAlchemy `JSON`. Datetimes are `DateTime(timezone=True)`.
  - **`Profile`:**
    - `id`, `name: str`
    - `keywords`, `block_words`, `locations`, `work_modes`, `job_types`, `company_types`, `skip_companies`: `list[str]`
    - `exp_min: int | None`, `exp_max: int | None`
    - `posted_within_days: int = 3`
    - `min_score: int = 40`
    - `auto_apply: bool = False`
    - `portal_auto_apply: dict = {"workday": False}`
    - `email_template: str = ""`
    - `archived: bool = False`
    - `created_at`
    - `to_spec() -> matching.ProfileSpec`
  - **`Job`:**
    - `id`, `portal: str`, `portal_job_id: str`, with `UniqueConstraint(portal, portal_job_id)`
    - `title`, `company`, `url`, `location_text`, `salary_text`, `description`
    - `work_mode: str | None`, `job_type: str | None`, `company_type: str | None`
    - `exp_min`, `exp_max`, `posted_at`
    - `skills: list[str]`, `emails: list[str]`
    - `external_url: str | None`, `external_kind: str | None` (`"workday"` | `"other"`)
    - `dedupe_key: str` (indexed)
    - `first_seen_at`
  - **`Application`:**
    - `id`, `job_id` (unique FK), `profile_id` (FK, nullable)
    - `score: int`, `matched_keywords: list[str]`
    - `status: str = "matched"`
    - `created_at`, `updated_at`
    - `events` relationship, ordered by `at`
  - **`ApplicationEvent`:** `id`, `application_id`, `kind: str`, `source: str`, `detail: str = ""`, `at`
  - **`PortalSettings`** (pk `portal`):
    - `scan_min_minutes = 15`, `scan_max_minutes = 25`
    - `gap_min_seconds = 45`, `gap_max_seconds = 180`
    - `daily_apply_cap = 25`
    - `active_start = "09:00"`, `active_end = "21:00"`
  - **`PortalState`** (pk `portal`):
    - `health = "ok"` (`"ok"` | `"needs_login"` | `"error"`)
    - `last_error = ""`
    - `last_scan_at`, `next_scan_at`
    - `last_stats: dict = {}`
  - **`AppSettings`** (singleton id=1): `paused = False`, `daily_mail_cap = 15`, `tailor_enabled = False`
  - **Constants:**
    - `APPLICATION_STATUSES = ("matched","needs_answer","queued","applying","applied","failed","skipped","interview","rejected","offer")`
    - `PORTALS = ("naukri","workday")`
  - **`ensure_defaults(session) -> None`**: creates a `PortalSettings` and a `PortalState` row for each portal, plus the `AppSettings` row, if missing. `init_db` calls it.

- [ ] **Step 1: Write the failing tests**

```python
def test_defaults_seeded(session):
    from jobapp.models import PortalSettings, AppSettings, ensure_defaults
    ensure_defaults(session)
    ps = session.get(PortalSettings, "naukri")
    assert (ps.scan_min_minutes, ps.scan_max_minutes, ps.gap_min_seconds, ps.gap_max_seconds,
            ps.daily_apply_cap, ps.active_start, ps.active_end) == (15, 25, 45, 180, 25, "09:00", "21:00")
    assert session.get(PortalSettings, "workday") is not None
    app = session.get(AppSettings, 1)
    assert (app.paused, app.daily_mail_cap, app.tailor_enabled) == (False, 15, False)

def test_job_unique_per_portal(session, make_job):
    import pytest, sqlalchemy.exc
    make_job(portal_job_id="X1")
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        make_job(portal_job_id="X1")

def test_profile_defaults(session):
    from jobapp.models import Profile
    p = Profile(name="DS", keywords=["Data Scientist"])
    session.add(p); session.flush()
    assert (p.posted_within_days, p.min_score, p.auto_apply, p.portal_auto_apply) == (3, 40, False, {"workday": False})
```

Add a `make_job(**overrides)` fixture to `conftest.py` that builds a valid `Job` with sensible defaults and flushes it.

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/test_models.py -v` → FAIL (import error)
- [ ] **Step 3: Implement `models.py`** as specified above.
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -am "feat: data model"` (after `git add backend/jobapp/models.py tests/`)

---

### Task 3: Google sign-in restricted to the owner

**Files:**
- Create: `backend/jobapp/auth.py`
- Modify: `backend/jobapp/main.py` (SessionMiddleware, auth router)
- Test: `tests/test_auth.py`

**Interfaces:**
- Consumes: `get_settings`, `get_secret("google_client_secret")`, `get_secret("session_secret")`
- Produces:
  - `GET /auth/login`: redirects to Google. Scopes `openid email profile`. Redirect URI `{public_base_url}/auth/callback`.
  - `GET /auth/callback`: on success sets `request.session["user"] = email` and redirects 302 to `/`. If the email isn't `owner_email` or `email_verified` is false, responds **403** with a plain "Not allowed" page and sets no session.
  - `POST /auth/logout`: clears the session; 204.
  - `GET /api/me -> {"email": str}` (requires the owner)
  - `auth.require_owner(request: Request) -> str`: returns the email, or raises `HTTPException(401)`.
  - `auth.oauth`: the Authlib `OAuth` registry with client `google`, using Google's OIDC metadata URL.
  - Test fixture `owner_client` in `conftest.py`: overrides `require_owner` to return `"owner@example.com"`.
- Session cookie: `SessionMiddleware(secret_key=get_secret("session_secret"), max_age=30*24*3600, same_site="lax", https_only=public_base_url.startswith("https"))`

- [ ] **Step 1: Write the failing tests.** Monkeypatch `auth.oauth.google.authorize_access_token` with an async fake that returns `{"userinfo": {...}}`.

```python
def test_owner_callback_sets_session(client, fake_google):
    fake_google(email="owner@example.com", verified=True)
    r = client.get("/auth/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert client.get("/api/me").json() == {"email": "owner@example.com"}

def test_other_account_forbidden(client, fake_google):
    fake_google(email="someone@else.com", verified=True)
    r = client.get("/auth/callback", follow_redirects=False)
    assert r.status_code == 403
    assert client.get("/api/me").status_code == 401

def test_unverified_owner_forbidden(client, fake_google):
    fake_google(email="owner@example.com", verified=False)
    assert client.get("/auth/callback", follow_redirects=False).status_code == 403

def test_api_requires_session(client):
    assert client.get("/api/me").status_code == 401
```

Set `JOBAPP_SESSION_SECRET` and `JOBAPP_GOOGLE_CLIENT_SECRET` in the `settings` fixture through `monkeypatch.setenv`.

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/test_auth.py -v` → FAIL
- [ ] **Step 3: Implement `auth.py`** and wire it into `create_app`. Compare emails case-insensitively.
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: owner-only Google sign-in"`

---

### Task 4: Profiles API

**Files:**
- Create: `backend/jobapp/api/__init__.py`, `backend/jobapp/api/schemas.py`, `backend/jobapp/api/profiles.py`
- Test: `tests/api/test_profiles.py`

**Interfaces:**
- Consumes: `Profile`, `require_owner`, `get_session`
- Produces (all under `require_owner`):
  - `GET /api/profiles -> list[ProfileOut]` (not archived, ordered by id)
  - `POST /api/profiles (ProfileIn) -> ProfileOut` (201)
  - `GET /api/profiles/{id} -> ProfileOut`
  - `PUT /api/profiles/{id} (ProfileIn) -> ProfileOut`
  - `DELETE /api/profiles/{id}`: sets `archived=True`; 204
- `ProfileIn` validation (422 on failure):
  - `name` non-empty, and `keywords` has at least 1 non-blank item
  - `work_modes ⊆ {"remote","hybrid","office"}`
  - `job_types ⊆ {"full_time","contract"}`
  - `posted_within_days` in 1..30
  - `exp_min <= exp_max` when both are set
  - `min_score` in 0..100
  - `portal_auto_apply` keys ⊆ `PORTALS`, values `bool | None`
- `ProfileOut` = `ProfileIn` + `id`.

- [ ] **Step 1: Write the failing tests**

```python
VALID = {"name": "Data Scientist · Pune", "keywords": ["Data Scientist", "Machine Learning", "GenAI"],
         "block_words": ["Sales", "Intern"], "locations": ["Pune", "Remote"], "work_modes": ["hybrid", "remote"],
         "job_types": ["full_time"], "company_types": ["product", "startup"], "exp_min": 2, "exp_max": 5,
         "skip_companies": ["Initech Global"]}

def test_create_and_list(owner_client):
    r = owner_client.post("/api/profiles", json=VALID)
    assert r.status_code == 201 and r.json()["posted_within_days"] == 3 and r.json()["auto_apply"] is False
    assert [p["name"] for p in owner_client.get("/api/profiles").json()] == ["Data Scientist · Pune"]

def test_rejects_empty_keywords(owner_client):
    assert owner_client.post("/api/profiles", json={**VALID, "keywords": [" "]}).status_code == 422

def test_rejects_bad_exp_range(owner_client):
    assert owner_client.post("/api/profiles", json={**VALID, "exp_min": 6, "exp_max": 2}).status_code == 422

def test_rejects_unknown_work_mode(owner_client):
    assert owner_client.post("/api/profiles", json={**VALID, "work_modes": ["moon"]}).status_code == 422

def test_delete_archives_and_keeps_applications(owner_client, session, make_job):
    from jobapp.models import Application, Profile
    pid = owner_client.post("/api/profiles", json=VALID).json()["id"]
    job = make_job()
    session.add(Application(job_id=job.id, profile_id=pid, score=80, matched_keywords=[])); session.commit()
    assert owner_client.delete(f"/api/profiles/{pid}").status_code == 204
    assert owner_client.get("/api/profiles").json() == []
    assert session.get(Profile, pid).archived is True
    assert session.query(Application).count() == 1

def test_requires_owner(client):
    assert client.get("/api/profiles").status_code == 401
```

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/api/test_profiles.py -v` → FAIL
- [ ] **Step 3: Implement `schemas.py` (the profile models) and `profiles.py`.** Trim and deduplicate the list items in validators.
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: search profiles API"`

---

### Task 5: Portal types and the Naukri parser (pure functions)

**Files:**
- Create: `backend/jobapp/portals/__init__.py`, `portals/base.py`, `portals/text.py`, `portals/naukri/__init__.py`, `portals/naukri/parse.py`
- Create: `tests/fixtures/naukri/search_sample.json`, `tests/fixtures/naukri/detail_sample.json`
- Test: `tests/portals/test_text.py`, `tests/portals/naukri/test_parse.py`

**Interfaces:**
- Produces (`portals/base.py`):

```python
@dataclass(frozen=True)
class JobPosting:
    portal: str; portal_job_id: str; title: str; company: str; url: str
    posted_at: datetime | None
    location_text: str = ""; work_mode: str | None = None; job_type: str | None = None
    company_type: str | None = None; exp_min: int | None = None; exp_max: int | None = None
    salary_text: str = ""; skills: tuple[str, ...] = (); description: str = ""

@dataclass(frozen=True)
class JobDetail:
    description: str; emails: tuple[str, ...] = (); external_url: str | None = None

class PortalNeedsLogin(Exception): ...
class PortalError(Exception): ...

class PortalAdapter(Protocol):
    name: str
    async def discover(self, profile: "ProfileSpec") -> list[JobPosting]: ...
    async def fetch_details(self, posting: JobPosting) -> JobDetail: ...

def external_kind(url: str | None) -> str | None  # "workday" if host endswith "myworkdayjobs.com", None if url falsy, else "other"
```

- Produces (`portals/text.py`):
  - `extract_emails(text: str) -> tuple[str, ...]`: lowercased, deduped, in order of appearance. Drops local parts that start with `noreply`/`no-reply`/`donotreply`, and domains `naukri.com`/`infoedge.com`. Strips HTML tags first.
  - `parse_exp_range(label: str) -> tuple[int | None, int | None]`
  - `parse_work_mode(location_label: str) -> str | None`: `"hybrid"` if it contains "hybrid"; `"remote"` if it contains "remote" or "work from home"; otherwise `None` (unknown, never guessed as office).
- Produces (`portals/naukri/parse.py`):
  - `parse_search_response(data: dict) -> tuple[list[JobPosting], int]`: returns (postings, skipped_count).
  - `parse_job_detail(data: dict) -> JobDetail`
- **Naukri field mapping** (from the public search JSON, `jobDetails[]`). Task 8 confirms or corrects it against a live capture, and all key names stay inside `parse.py`:

  | Naukri field | Maps to |
  |---|---|
  | `jobId` | `portal_job_id` |
  | `title` | `title` |
  | `companyName` | `company` |
  | `jdURL` (prefix `https://www.naukri.com` if relative) | `url` |
  | `createdDate` (epoch ms) | `posted_at` (UTC) |
  | `placeholders[type=="location"].label` | `location_text` (and `work_mode` via `parse_work_mode`) |
  | `placeholders[type=="experience"].label` | `exp_min` / `exp_max` |
  | `placeholders[type=="salary"].label` | `salary_text` |
  | `tagsAndSkills` (comma-separated) | `skills` |
  | `jobDescription` (HTML) | `description`, tags stripped |

  An item missing `jobId`, `title`, `companyName` or `jdURL` is skipped and counted.
- **Detail mapping:** `jobDetails.description` → `description`. `jobDetails.applyRedirectUrl` (may be absent) → `external_url`. Emails come from the description.

- [ ] **Step 1: Write the fixtures.**
  - `search_sample.json`: `{"jobDetails": [...]}` with 4 items:
    - (a) complete, location label `"Hybrid - Pune"`, experience `"3-5 Yrs"`, skills `"Python,Machine Learning,Azure"`, description containing `Send CV to hr@acmehealth.in`, `createdDate` `1796300000000`
    - (b) remote, location `"Remote"`
    - (c) missing `companyName`
    - (d) missing `jobId`
  - `detail_sample.json`: one with `applyRedirectUrl` set to `"https://acme.wd3.myworkdayjobs.com/en-US/careers/job/123"`.

- [ ] **Step 2: Write the failing tests**

```python
def test_parse_complete_item():
    postings, skipped = parse_search_response(load("search_sample.json"))
    p = postings[0]
    assert (p.portal, p.title, p.company, p.work_mode, p.exp_min, p.exp_max) == ("naukri", "Data Scientist", "Acme Health", "hybrid", 3, 5)
    assert p.skills == ("Python", "Machine Learning", "Azure")
    assert p.posted_at == datetime.fromtimestamp(1796300000, tz=timezone.utc)
    assert p.url.startswith("https://www.naukri.com/")

def test_malformed_items_are_skipped():
    postings, skipped = parse_search_response(load("search_sample.json"))
    assert len(postings) == 2 and skipped == 2

def test_remote_mode():
    assert parse_search_response(load("search_sample.json"))[0][1].work_mode == "remote"

def test_detail_external_workday():
    d = parse_job_detail(load("detail_sample.json"))
    assert external_kind(d.external_url) == "workday"

def test_external_kind_other_and_none():
    assert external_kind("https://careers.acme.com/apply") == "other" and external_kind(None) is None

def test_extract_emails_filters_noreply():
    assert extract_emails("<p>Mail HR@Acme.in or noreply@acme.in, also hr@acme.in</p>") == ("hr@acme.in",)

def test_parse_exp_range():
    assert parse_exp_range("3-5 Yrs") == (3, 5) and parse_exp_range("Fresher") == (0, 0) and parse_exp_range("") == (None, None)

def test_unknown_work_mode_is_none():
    assert parse_work_mode("Pune") is None
```

- [ ] **Step 3: Run them to confirm they fail.** `uv run pytest tests/portals -v` → FAIL
- [ ] **Step 4: Implement `base.py`, `text.py` and `parse.py`.** Use the standard-library `html.parser` to strip tags.
- [ ] **Step 5: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 6: Commit**: `git commit -m "feat: portal types and Naukri parser"`

---

### Task 6: Matching

**Files:**
- Create: `backend/jobapp/matching.py`
- Test: `tests/test_matching.py`

**Interfaces:**
- Consumes: `JobPosting`
- Produces:
  - `ProfileSpec` (frozen dataclass): `id: int | None`, `name: str`, `keywords`, `block_words`, `locations`, `work_modes`, `job_types`, `company_types`, `skip_companies` (all `tuple[str, ...]`, default `()`), `exp_min: int | None = None`, `exp_max: int | None = None`, `posted_within_days: int = 3`, `min_score: int = 40`
  - `MatchResult` (frozen): `score: int`, `matched_keywords: tuple[str, ...]`
  - `evaluate(posting: JobPosting, profile: ProfileSpec, now: datetime) -> MatchResult | None`
  - `Profile.to_spec()` in `models.py` (modify) returns a `ProfileSpec`.
- **Rules.** Every comparison is case-insensitive. An **unknown posting field always passes** its filter.
  1. **Block words:** a block word appearing as a whole word in the **title** → reject. (Title only, so one mention in a description doesn't hide a good job.)
  2. **Skip companies:** reject if the normalized company name contains any skip entry.
  3. **Recency:** reject if `posted_at < now - posted_within_days days`.
  4. **Work mode:** reject if the posting's mode is known, `profile.work_modes` is non-empty, and the mode isn't in the list.
  5. **Job type and company type:** same rule as work mode.
  6. **Location:** pass if `profile.locations` is empty; or the posting is remote and `"remote"` is in the locations; or any non-remote profile location is a substring of `location_text`; or `location_text` is empty.
  7. **Experience:** reject if both ranges are known and don't overlap.
  8. **Score:** a keyword matches when it appears as a whole word or phrase in the title, skills or description. `score = round(100 * matched / len(keywords))`. Reject if `score < min_score`.

- [ ] **Step 1: Write the failing tests.** Use a `posting(**kw)` helper whose base is "Data Scientist" at "Acme Health", location "Hybrid - Pune", mode hybrid, 3–5 yrs, skills ("Python","Machine Learning"), posted 1 day ago. Use a `spec(**kw)` helper with keywords ("Data Scientist","Machine Learning","GenAI","LLM"), locations ("Pune","Remote"), modes ("hybrid","remote").

```python
NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)

def test_good_match_scores():
    r = evaluate(posting(), spec(), NOW)
    assert r.score == 50 and r.matched_keywords == ("Data Scientist", "Machine Learning")

def test_block_word_in_title_rejects():
    assert evaluate(posting(title="Data Scientist - Sales Analytics"), spec(block_words=("Sales",)), NOW) is None

def test_block_word_in_description_only_passes():
    assert evaluate(posting(description="work with sales team"), spec(block_words=("Sales",)), NOW) is not None

def test_skip_company():
    assert evaluate(posting(company="Initech Global Health Ltd"), spec(skip_companies=("Initech Global",)), NOW) is None

def test_too_old_rejected():
    assert evaluate(posting(posted_at=NOW - timedelta(days=4)), spec(posted_within_days=3), NOW) is None

def test_office_rejected_when_only_remote_hybrid():
    assert evaluate(posting(work_mode="office"), spec(), NOW) is None

def test_unknown_mode_passes():
    assert evaluate(posting(work_mode=None), spec(), NOW) is not None

def test_location_mismatch_rejected():
    assert evaluate(posting(location_text="Chennai", work_mode=None), spec(), NOW) is None

def test_remote_posting_passes_when_remote_listed():
    assert evaluate(posting(location_text="Remote", work_mode="remote"), spec(), NOW) is not None

def test_experience_no_overlap_rejected():
    assert evaluate(posting(exp_min=8, exp_max=12), spec(exp_min=2, exp_max=5), NOW) is None

def test_below_min_score_rejected():
    assert evaluate(posting(title="Analyst", skills=(), description=""), spec(), NOW) is None

def test_whole_word_only():
    assert evaluate(posting(title="Data Scientist", skills=(), description="ALLM tools"), spec(keywords=("LLM",), min_score=1), NOW) is None
```

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/test_matching.py -v` → FAIL
- [ ] **Step 3: Implement `matching.py` and `Profile.to_spec()`.** Match words with `re` and `\b` boundaries around the escaped keyword.
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: profile matching"`

---

### Task 7: Ingest and dedupe

**Files:**
- Create: `backend/jobapp/ingest.py`
- Test: `tests/test_ingest.py`

**Interfaces:**
- Consumes: `evaluate`, `ProfileSpec`, `JobPosting`, `JobDetail`, `external_kind`, the ORM models
- Produces:
  - `dedupe_key(company: str, title: str) -> str`: lowercase; strip punctuation; drop the tokens `pvt private ltd limited inc llp co`; collapse spaces; join as `"{company}|{title}"`.
  - `@dataclass Candidate`: `posting: JobPosting`, `profile_id: int`, `match: MatchResult`
  - `select_new_matches(session, postings: list[JobPosting], profiles: list[ProfileSpec], now: datetime) -> tuple[list[Candidate], dict]`. The stats dict has keys `seen`, `duplicate`, `filtered`, `new`.
    - A posting is a **duplicate** if a `Job` with the same `(portal, portal_job_id)` exists (whatever its application status, so skipped jobs never come back), or if an `Application` created in the last 30 days has a job with the same `dedupe_key`.
    - Otherwise it's evaluated against every profile, and the **highest score wins**. Ties go to the lowest profile id.
    - Postings duplicated within the same batch count once.
  - `store_match(session, c: Candidate, detail: JobDetail, now: datetime) -> Application`:
    - inserts the `Job`, with `emails` and `external_url`/`external_kind` from `detail` and `description = detail.description or posting.description`
    - inserts an `Application` with `status="matched"`
    - inserts an `ApplicationEvent(kind="matched", source=portal)`
    - commits

- [ ] **Step 1: Write the failing tests**

```python
def test_dedupe_key_normalises():
    assert dedupe_key("Acme Health Pvt. Ltd.", "Data Scientist!") == dedupe_key("ACME HEALTH", "data scientist")

def test_new_match_selected_and_stored(session):
    cands, stats = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)
    assert stats == {"seen": 1, "duplicate": 0, "filtered": 0, "new": 1}
    app = store_match(session, cands[0], JobDetail(description="x", emails=("hr@acme.in",), external_url=None), NOW)
    assert app.status == "matched" and app.job.emails == ["hr@acme.in"] and app.events[0].kind == "matched"

def test_skipped_job_not_resurfaced(session):
    app = store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    app.status = "skipped"; session.commit()
    cands, stats = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW + timedelta(hours=1))
    assert cands == [] and stats["duplicate"] == 1

def test_same_company_title_within_30_days_is_duplicate(session):
    store_match(session, select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0], DETAIL, NOW)
    cands, _ = select_new_matches(session, [posting("N2")], [spec(id=1)], NOW + timedelta(days=5))
    assert cands == []

def test_best_profile_wins(session):
    cands, _ = select_new_matches(session, [posting("N1")], [spec(id=1, keywords=("GenAI",), min_score=0), spec(id=2)], NOW)
    assert cands[0].profile_id == 2

def test_external_kind_stored(session):
    c = select_new_matches(session, [posting("N1")], [spec(id=1)], NOW)[0][0]
    app = store_match(session, c, JobDetail(description="x", external_url="https://careers.acme.com/a"), NOW)
    assert app.job.external_kind == "other"
```

The `posting(id)`, `spec(...)` and `DETAIL` helpers live in `tests/helpers.py`, shared with Task 6. Move Task 6's helpers there.

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/test_ingest.py -v` → FAIL
- [ ] **Step 3: Implement `ingest.py`.**
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: ingest with dedupe"`

---

### Task 8: Browser manager, the Naukri adapter, owner login and a live probe

**Files:**
- Create: `backend/jobapp/browser.py`, `portals/naukri/filters.py`, `portals/naukri/adapter.py`, `portals/naukri/login.py`, `portals/naukri/probe.py`
- Create: `tests/fixtures/naukri/live_search.json` (captured in Step 6)
- Test: `tests/portals/naukri/test_filters.py`, `tests/portals/naukri/test_adapter.py`

**Interfaces:**
- Consumes: `parse_search_response`, `parse_job_detail`, `ProfileSpec`, `PortalNeedsLogin`, `PortalError`, `get_settings`
- Produces:
  - `BrowserManager(data_dir: Path, headless: bool = False)`, with methods:
    - `async context(portal: str) -> BrowserContext`: a lazily started `chromium.launch_persistent_context(data_dir/"browser"/portal, viewport={"width": 1366, "height": 860}, locale="en-IN", timezone_id="Asia/Kolkata")`
    - `async close()`
  - `filters.build_search_url(profile: ProfileSpec, page: int = 1) -> str`
    - Base: `https://www.naukri.com/{slug(keywords[0])}-jobs-in-{slug(first non-remote location or "india")}`, with suffix `-{page}` when page > 1
    - Query params: `k=", ".join(keywords)`, `l=", ".join(non-remote locations)` (omitted if none), `jobAge=posted_within_days`, `experience=exp_min` (omitted if None), plus `wfhType` and the company-type param from the constants
    - Constants: `WORK_MODE_PARAM = "wfhType"`, `WORK_MODE_IDS = {"office": "0", "remote": "2", "hybrid": "3"}`, `COMPANY_TYPE_PARAM`, `COMPANY_TYPE_IDS: dict[str, str]`. Step 6 verifies or corrects all of them from the live response's filter clusters; tests are updated to match.
  - `NaukriAdapter(browser: BrowserManager, max_pages: int = 3)`, with `name = "naukri"`:
    - **`discover(profile)`**: for each page, open the URL in one reused page and wait (≤ 20 s) for the response whose URL contains `/jobapi/v3/search`. Parse it, and stop when a page returns fewer than 20 items. Wait a random 4–9 s between pages.
    - **`fetch_details(posting)`**: open `posting.url` and wait for a response containing `/jobapi/v4/job/`. Parse it. If no JSON arrives, fall back to `JobDetail(description=posting.description, emails=extract_emails(posting.description))`.
    - **Login wall**: if the final URL contains `/nlogin` or `login`, or the search response status is 401/403, raise `PortalNeedsLogin`. Any other non-200 or a timeout raises `PortalError`.
    - **Response handling** is isolated in `async _capture_json(page, url, marker: str) -> tuple[int, dict | None, str]`, which returns (status, json, final_url). Tests monkeypatch it.
  - `python -m jobapp.portals.naukri.login`: opens a headed persistent context at naukri.com/nlogin and polls (every 3 s, up to 10 min) until the `nauk_at` cookie is present (a confirmed login cookie; verify in Step 6). Prints "Logged in" and closes.
  - `python -m jobapp.portals.naukri.probe --keyword "data scientist" --location pune`: runs a real `discover` for a throwaway spec, writes the raw first-page JSON to `tests/fixtures/naukri/live_search.json`, and prints the parsed count, the skipped count and the filter cluster names/ids found in the JSON.

- [ ] **Step 1: Write the failing tests**

```python
def test_build_search_url_basic():
    u = build_search_url(spec(keywords=("Data Scientist", "ML"), locations=("Pune", "Remote"), work_modes=("hybrid",), exp_min=2, posted_within_days=3))
    assert u.startswith("https://www.naukri.com/data-scientist-jobs-in-pune?")
    q = parse_qs(urlparse(u).query)
    assert q["k"] == ["Data Scientist, ML"] and q["l"] == ["Pune"] and q["jobAge"] == ["3"] and q["experience"] == ["2"]
    assert q[WORK_MODE_PARAM] == [WORK_MODE_IDS["hybrid"]]

def test_page_suffix():
    assert "-jobs-in-pune-2?" in build_search_url(spec(locations=("Pune",)), page=2)

async def test_login_wall_raises_needs_login(monkeypatch):
    a = NaukriAdapter(FakeBrowser())
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=None, final_url="https://www.naukri.com/nlogin/login"))
    with pytest.raises(PortalNeedsLogin):
        await a.discover(spec())

async def test_discover_parses_and_stops_on_short_page(monkeypatch):
    a = NaukriAdapter(FakeBrowser(), max_pages=3)
    monkeypatch.setattr(a, "_capture_json", fake_capture(status=200, data=load("search_sample.json"), final_url="https://www.naukri.com/x"))
    monkeypatch.setattr("jobapp.portals.naukri.adapter.asyncio.sleep", no_sleep)
    assert len(await a.discover(spec())) == 2   # one page only: sample has < 20 items
```

`FakeBrowser.context()` returns an object whose `new_page()` returns a dummy. `fake_capture` and `no_sleep` go in `tests/helpers.py`.

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/portals/naukri -v` → FAIL
- [ ] **Step 3: Implement `browser.py`, `filters.py`, `adapter.py`, `login.py` and `probe.py`.**
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Owner login (manual; the owner must be present).** Run `uv run python -m jobapp.portals.naukri.login`. The owner completes the login and any OTP in the opened window.
  Expected: prints `Logged in`.
- [ ] **Step 6: Live probe and mapping check.** Run `uv run python -m jobapp.portals.naukri.probe --keyword "data scientist" --location pune`.
  Expected: parsed count > 0 and skipped count ≤ 2.
  - If the counts are wrong, correct the key mapping in `parse.py` (and only there) against `live_search.json`.
  - From the printed clusters, correct `WORK_MODE_IDS`, `COMPANY_TYPE_PARAM` and `COMPANY_TYPE_IDS` in `filters.py`, and the login cookie name in `login.py`.
  - Add a test:

```python
def test_parse_live_fixture():
    postings, skipped = parse_search_response(load("live_search.json"))
    assert len(postings) > 0 and skipped <= 2
    assert all(p.title and p.company and p.url.startswith("https://") and p.posted_at for p in postings)
```

- [ ] **Step 7: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 8: Commit**: `git commit -m "feat: Naukri adapter with login bootstrap and live-verified mapping"`

---

### Task 9: Pacing, scan scheduler and the settings API

**Files:**
- Create: `backend/jobapp/pacing.py`, `backend/jobapp/scanner.py`, `backend/jobapp/api/settings.py`
- Modify: `backend/jobapp/main.py` (lifespan starts or stops `ScanScheduler` when `scheduler_enabled`), `api/schemas.py`
- Test: `tests/test_pacing.py`, `tests/test_scanner.py`, `tests/api/test_settings.py`

**Interfaces:**
- Consumes: `PortalSettings`, `PortalState`, `AppSettings`, `Profile.to_spec`, `select_new_matches`, `store_match`, `PortalAdapter`, `PortalNeedsLogin`, `PortalError`
- Produces:
  - `pacing.next_scan_delay(ps: PortalSettings, rng: random.Random) -> float`: seconds, uniform in `[scan_min_minutes*60, scan_max_minutes*60]`
  - `pacing.is_active(ps, now: datetime) -> bool`: local time (Asia/Kolkata) in `[active_start, active_end)`
  - `pacing.seconds_until_active(ps, now) -> float`: 0 if active, else seconds until the next `active_start`, plus a random 0–300 s from the given rng
  - `scanner.run_scan(session, adapter: PortalAdapter, now: datetime, detail_delay: Callable[[], Awaitable[None]]) -> dict`
    - If `AppSettings.paused` or `PortalState.health == "needs_login"`, returns `{"skipped": "paused" | "needs_login"}` and does nothing.
    - Otherwise runs discover for each non-archived profile, then `select_new_matches`, then for each candidate `await detail_delay()`, `fetch_details` and `store_match`.
    - Updates `PortalState.last_scan_at`, `last_stats`, `health="ok"` and `last_error=""`.
    - On `PortalNeedsLogin`: `health="needs_login"`, `last_error="Naukri login expired — log in on the Mac"`.
    - On `PortalError`: `health="error"` with the message. The next scheduled scan still runs.
  - `scanner.ScanScheduler(session_factory, adapters: dict[str, PortalAdapter], rng)`, with:
    - `start()`: schedules each portal's first scan 10 s after start
    - `shutdown()`
    - `scan_now(portal)`: runs immediately, unless one is already running for that portal
    - After every run it reschedules with `seconds_until_active` (if inactive) or `next_scan_delay`, and stores `PortalState.next_scan_at`.
    - `detail_delay` is a random 3–8 s sleep.
    - Plan 1 registers only `"naukri"`.
  - Settings API (all owner-only):
    - `GET /api/settings/portals/{portal} -> PortalSettingsOut`
    - `PUT /api/settings/portals/{portal} (PortalSettingsIn)` validates: min ≤ max for both ranges; mins ≥ 1; `daily_apply_cap` 1..200; `HH:MM` times with start < end; unknown portal → 404
    - `GET /api/settings/app`; `PUT /api/settings/app` (`daily_mail_cap` 1..100, `tailor_enabled` bool)
    - `POST /api/pause`, `POST /api/resume`: toggle `AppSettings.paused`; 204
    - `POST /api/portals/{portal}/scan`: 202, calls `scan_now`. 409 if paused.
    - `POST /api/portals/{portal}/login-ok`: resets `health` to `"ok"`, after the owner re-runs the login script; 204

- [ ] **Step 1: Write the failing tests**

```python
def test_next_scan_delay_in_range():
    ps = PortalSettings(portal="naukri", scan_min_minutes=15, scan_max_minutes=25)
    ds = [next_scan_delay(ps, random.Random(i)) for i in range(50)]
    assert all(900 <= d <= 1500 for d in ds) and len(set(ds)) > 1

def test_is_active_kolkata():
    ps = PortalSettings(portal="naukri", active_start="09:00", active_end="21:00")
    assert is_active(ps, datetime(2026, 12, 4, 3, 31, tzinfo=timezone.utc))      # 09:01 IST
    assert not is_active(ps, datetime(2026, 12, 4, 15, 31, tzinfo=timezone.utc)) # 21:01 IST

async def test_run_scan_stores_matches(session, profile_row):
    stats = await run_scan(session, FakeAdapter(postings=[posting("N1")]), NOW, no_sleep)
    assert stats["new"] == 1 and session.get(PortalState, "naukri").health == "ok"

async def test_needs_login_pauses_portal(session, profile_row):
    await run_scan(session, FakeAdapter(raises=PortalNeedsLogin()), NOW, no_sleep)
    assert session.get(PortalState, "naukri").health == "needs_login"
    again = FakeAdapter(postings=[posting("N1")])
    assert await run_scan(session, again, NOW, no_sleep) == {"skipped": "needs_login"} and again.calls == 0

async def test_paused_skips(session, profile_row):
    session.get(AppSettings, 1).paused = True; session.commit()
    assert await run_scan(session, FakeAdapter(postings=[]), NOW, no_sleep) == {"skipped": "paused"}

def test_put_portal_settings_validates(owner_client):
    assert owner_client.put("/api/settings/portals/naukri", json={**PS_OK, "scan_min_minutes": 30, "scan_max_minutes": 20}).status_code == 422
    assert owner_client.put("/api/settings/portals/workday", json=PS_OK).status_code == 200
    assert owner_client.put("/api/settings/portals/linkedin", json=PS_OK).status_code == 404

def test_pause_resume(owner_client, session):
    owner_client.post("/api/pause"); assert owner_client.get("/api/settings/app").json()["paused"] is True
    owner_client.post("/api/resume"); assert owner_client.get("/api/settings/app").json()["paused"] is False
```

`PS_OK` is the default settings as a dict. `FakeAdapter` records `calls` and goes in `tests/helpers.py`.

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/test_pacing.py tests/test_scanner.py tests/api/test_settings.py -v` → FAIL
- [ ] **Step 3: Implement `pacing.py`, `scanner.py` (APScheduler `AsyncIOScheduler`, one `date`-trigger job per portal, re-added after each run), `api/settings.py` and the lifespan wiring.**
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: randomized scan scheduler, pacing and settings API"`

---

### Task 10: Applications, Review, Tracker and Home API

**Files:**
- Create: `backend/jobapp/chips.py`, `backend/jobapp/api/applications.py`, `backend/jobapp/api/home.py`
- Modify: `api/schemas.py`
- Test: `tests/test_chips.py`, `tests/api/test_applications.py`, `tests/api/test_home.py`

**Interfaces:**
- Consumes: the ORM models, `local_day_bounds`, `PortalState`, `PortalSettings`
- Produces:
  - `chips.chips_for(status: str, event_kinds: list[str]) -> list[str]`: ordered unique subset of `["applied","mail_sent","viewed","replied","replied_probable","interview","rejected","offer","failed"]`. `applied` appears if the status is `applied` or any `applied` event exists. Outcome statuses add their own chip.
  - `ApplicationCard` (response model):
    - `id`, `status`, `score`, `matched_keywords`
    - `profile_name: str | None`
    - `chips: list[str]`, `updated_at`
    - `job`: `{portal, title, company, url, location_text, work_mode, job_type, salary_text, posted_at, emails, external_url, external_kind}`
  - `ApplicationDetail` = `ApplicationCard` + `events: list[{kind, source, detail, at}]` (newest first)
  - Endpoints (owner-only):
    - `GET /api/review -> {"ready": list[ApplicationCard], "needs_answer": list[ApplicationCard]}`: `status=="matched"` goes to ready and `"needs_answer"` to needs_answer (that one stays empty in Plan 1). Sorted by score desc, then `posted_at` desc.
    - `POST /api/applications/{id}/skip`: only from `matched`/`needs_answer`, else 409. Sets status `skipped` and adds a `skipped` event (source `owner`). Returns the card.
    - `POST /api/applications/{id}/mark-applied`: from `matched`/`needs_answer`/`failed`, else 409. Sets `applied` and adds an `applied` event (source `manual`).
    - `POST /api/applications/{id}/status {"status": "interview"|"rejected"|"offer"}`: only when the current status is `applied` or an outcome status, else 409. Adds a `status_set` event with the status as detail.
    - `GET /api/applications?filter=all|replied|interview|failed&q=<text>`: excludes `matched`, `needs_answer` and `skipped`. `q` matches the title or company (case-insensitive). Newest `updated_at` first. Returns `{"items": [...], "counts": {"all","replied","interview","failed"}}`.
    - `GET /api/applications/{id} -> ApplicationDetail` (404 if missing)
    - `GET /api/home ->`

      ```
      {"today": {"applied", "mails_sent", "needs_review", "replies"},
       "worker": {"paused", "portals": [{"portal", "health", "last_error",
                                         "next_scan_at", "last_scan_at",
                                         "applied_today", "daily_apply_cap"}]},
       "needs_you": [ApplicationCard]}
      ```

      - "Today" uses Asia/Kolkata day bounds over event timestamps: `applied` events count toward `applied`; `mail_sent` and `replied` events count the same way.
      - `needs_review` = the count of `matched` + `needs_answer`.
      - `needs_you` = `needs_answer` + `failed` applications (newest first, max 10).
      - Portals are listed in `PORTALS` order, but only those registered with the scheduler. Plan 1: naukri.

- [ ] **Step 1: Write the failing tests.** Seed data with a `make_application(status=..., events=[...], score=..., title=...)` fixture in `conftest.py`.

```python
def test_chips():
    assert chips_for("applied", ["matched", "applied", "mail_sent"]) == ["applied", "mail_sent"]
    assert chips_for("interview", ["applied", "status_set"]) == ["applied", "interview"]

def test_review_sorted_by_score(owner_client, make_application):
    make_application(status="matched", score=60); make_application(status="matched", score=92); make_application(status="applied")
    r = owner_client.get("/api/review").json()
    assert [c["score"] for c in r["ready"]] == [92, 60] and r["needs_answer"] == []

def test_skip_then_conflict(owner_client, make_application):
    a = make_application(status="matched")
    assert owner_client.post(f"/api/applications/{a.id}/skip").json()["status"] == "skipped"
    assert owner_client.post(f"/api/applications/{a.id}/skip").status_code == 409

def test_mark_applied_adds_event_and_chip(owner_client, make_application):
    a = make_application(status="matched")
    card = owner_client.post(f"/api/applications/{a.id}/mark-applied").json()
    assert card["status"] == "applied" and card["chips"] == ["applied"]
    detail = owner_client.get(f"/api/applications/{a.id}").json()
    assert detail["events"][0]["kind"] == "applied" and detail["events"][0]["source"] == "manual"

def test_outcome_requires_applied(owner_client, make_application):
    a = make_application(status="matched")
    assert owner_client.post(f"/api/applications/{a.id}/status", json={"status": "interview"}).status_code == 409

def test_tracker_excludes_review_and_skipped_and_searches(owner_client, make_application):
    make_application(status="matched"); make_application(status="skipped")
    make_application(status="applied", title="Data Scientist", company="Orbit")
    make_application(status="applied", title="ML Engineer", company="PayKart")
    r = owner_client.get("/api/applications", params={"q": "orbit"}).json()
    assert [i["job"]["company"] for i in r["items"]] == ["Orbit"] and r["counts"]["all"] == 2

def test_home_counts_today_in_kolkata(owner_client, make_application, time_machine):
    time_machine.move_to(datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    make_application(status="applied", events=[("applied", datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))])
    make_application(status="applied", events=[("applied", datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc))])  # 23:30 IST Dec 3
    make_application(status="matched")
    h = owner_client.get("/api/home").json()
    assert h["today"]["applied"] == 1 and h["today"]["needs_review"] == 1
    assert h["worker"]["portals"][0]["portal"] == "naukri" and h["worker"]["portals"][0]["daily_apply_cap"] == 25
```

- [ ] **Step 2: Run them to confirm they fail.** `uv run pytest tests/test_chips.py tests/api/test_applications.py tests/api/test_home.py -v` → FAIL
- [ ] **Step 3: Implement `chips.py`, `applications.py` and `home.py`.** Every state change bumps `updated_at`.
- [ ] **Step 4: Run the tests.** `uv run pytest -v` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: review, tracker and home API"`

---

### Task 11: Frontend shell (PWA, theme, auth gate, tabs), served by FastAPI

**Files:**
- Create:
  - `frontend/` via `npm create vite@latest frontend -- --template react-ts`
  - `frontend/src/theme.css`
  - `frontend/src/api/{client,types}.ts`
  - `frontend/src/components/{TabBar,Chip,JobCard}.tsx`
  - `frontend/src/App.tsx`
  - `frontend/vite.config.ts`
  - `frontend/src/test/setup.ts`
- Modify: `backend/jobapp/main.py` (static files + SPA fallback)
- Test: `frontend/src/App.test.tsx`, `tests/test_static.py`

**Interfaces:**
- Consumes: `/api/me`, plus the response shapes from Tasks 4, 9 and 10 (mirrored in `types.ts`)
- Produces:
  - `api/client.ts`: `apiGet<T>(path)` and `apiSend<T>(method, path, body?)`. Both use `credentials: "include"`. On 401 they set `window.location.href = "/auth/login"`. Errors throw `ApiError {status, message}`.
  - `types.ts`: `Profile`, `ProfileInput`, `ApplicationCard`, `ApplicationDetail`, `Home`, `PortalSettings`, `AppSettings`, `ChipKind`. Field names are exactly as in Tasks 4, 9 and 10.
  - `<Chip kind>`, with labels:

    | kind | label |
    |---|---|
    | applied | Applied |
    | mail_sent | Mail sent |
    | viewed | Viewed |
    | replied | Replied ✉ |
    | replied_probable | Replied? |
    | interview | Interview |
    | rejected | Rejected |
    | offer | Offer |
    | failed | Failed |

    Colours: applied/interview/offer use ok; mail_sent uses accent; replied uses violet; failed/rejected use bad; viewed uses neutral.
  - `<JobCard card actions?>`: logo initial (colour derived from the company name hash), title, company · location, score badge, chips for portal / posted-ago / work mode / job type / salary, the "Matches …" line, and an "Apply on company site" chip when `external_kind === "other"`.
  - `<TabBar>`: Home `/`, Review `/review` (badge = `today.needs_review`), Tracker `/tracker`, Profiles `/profiles`, More `/more`.
  - Routes render placeholder screens that Tasks 12–14 replace.
  - `theme.css`: the CSS variables from `.superpowers/mockups/screens-v1.html`. The light set is in `:root`; the dark set is under `@media (prefers-color-scheme: dark)`.
  - **PWA:** `vite-plugin-pwa` with manifest `{name: "Job App", short_name: "Jobs", display: "standalone", start_url: "/", theme_color: "#2f5bea", background_color: "#f2f3f7"}`, 192/512 icons (a simple generated "J" on accent), and `registerType: "autoUpdate"`. Also the `<meta name="apple-mobile-web-app-capable">` and status-bar meta tags, and the apple-touch-icon.
  - **Dev:** vite proxies `/api` and `/auth` to `http://127.0.0.1:8000`.
  - **Backend:** if `settings.frontend_dist/index.html` exists, mount `/assets` and serve the other files. Any non-`/api`, non-`/auth` GET returns `index.html`.
  - React Query `QueryClient` with `refetchOnWindowFocus: true`.

- [ ] **Step 1: Install Node and scaffold**

```bash
brew install node
cd frontend && npm create vite@latest . -- --template react-ts && npm i react-router-dom @tanstack/react-query && npm i -D vite-plugin-pwa vitest jsdom @testing-library/react @testing-library/jest-dom
```

Expected: the installs exit 0.

- [ ] **Step 2: Write the failing tests**

`frontend/src/App.test.tsx`:

```tsx
test("renders five tabs when signed in", async () => {
  mockFetch({ "/api/me": { email: "owner@example.com" }, "/api/home": HOME_FIXTURE });
  render(<App />);
  for (const t of ["Home", "Review", "Tracker", "Profiles", "More"]) expect(await screen.findByText(t)).toBeInTheDocument();
});
test("redirects to login on 401", async () => {
  mockFetch({ "/api/me": 401 });
  render(<App />);
  await waitFor(() => expect(window.location.href).toContain("/auth/login"));
});
```

`mockFetch` lives in `src/test/setup.ts`. `HOME_FIXTURE` lives in `src/test/fixtures.ts` and matches the Task 10 shape.

`tests/test_static.py`:

```python
def test_spa_fallback(tmp_path, settings_factory):
    (tmp_path / "index.html").write_text("<html>app</html>")
    c = TestClient(create_app(settings_factory(frontend_dist=tmp_path)))
    assert c.get("/tracker").text == "<html>app</html>"
    assert c.get("/api/nope").status_code == 404
```

- [ ] **Step 3: Run them to confirm they fail.** `cd frontend && npx vitest run` → FAIL; `uv run pytest tests/test_static.py -v` → FAIL
- [ ] **Step 4: Implement the shell, components, theme and PWA config, plus the backend static serving.**
- [ ] **Step 5: Run the tests and the build.**
  - `cd frontend && npx vitest run && npm run build` → tests PASS, and `dist/` contains `manifest.webmanifest` and `sw.js`
  - `uv run pytest -v` → PASS
- [ ] **Step 6: Commit**: `git commit -m "feat: PWA shell with theme, tabs and auth gate"`

---

### Task 12: Home and Review screens

**Files:**
- Create: `frontend/src/screens/Home.tsx`, `frontend/src/screens/Review.tsx`
- Test: `frontend/src/screens/Home.test.tsx`, `frontend/src/screens/Review.test.tsx`

**Interfaces:**
- Consumes:
  - `GET /api/home`, `GET /api/review`
  - `POST /api/applications/{id}/skip`, `POST /api/applications/{id}/mark-applied`
  - `POST /api/pause`, `POST /api/resume`, `POST /api/portals/{portal}/scan`
  - `<JobCard>`, `<Chip>`
- Behaviour (layout per mockup screens 1–2):
  - **Home:**
    - A greeting, and a hero with "{applied} applied" plus Mail sent / Need review / Replies tiles.
    - A "Mac worker" card per portal:
      - Status dot: ok = green "Online"; paused = amber "Paused"; needs_login = red "Log in to Naukri on the Mac"; error = red with `last_error`.
      - "next scan in N min", from `next_scan_at`.
      - A cap bar `applied_today / daily_apply_cap`.
      - A "Pause"/"Resume" button and a "Scan now" button.
    - A "Needs you" list from `needs_you`.
    - Polls every 60 s.
  - **Review:**
    - A segmented control, "Ready · n" / "Needs answer · n".
    - Each card has the buttons **Skip**, **Open** (opens `job.external_url ?? job.url` in a new tab) and **Mark applied**. Plan 2 replaces Mark applied with the one-tap Apply.
    - Skip and Mark applied remove the card optimistically. If the request fails, the card is restored and a toast shows the error.
    - Empty state: "No new matches. Next scan in N min."

- [ ] **Step 1: Write the failing tests**

```tsx
test("home shows needs_login warning", async () => {
  mockFetch({ "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, health: "needs_login" }] } } });
  renderAt("/");
  expect(await screen.findByText("Log in to Naukri on the Mac")).toBeInTheDocument();
});
test("review skip removes card and calls API", async () => {
  const calls = mockFetch({ "/api/review": { ready: [CARD_92, CARD_60], needs_answer: [] }, "POST /api/applications/1/skip": { ...CARD_92, status: "skipped" } });
  renderAt("/review");
  await userEvent.click((await screen.findAllByText("Skip"))[0]);
  await waitFor(() => expect(screen.queryByText(CARD_92.job.title)).toBeNull());
  expect(calls).toContainEqual(["POST", "/api/applications/1/skip"]);
});
test("external job shows company-site chip and Open uses external_url", async () => {
  mockFetch({ "/api/review": { ready: [{ ...CARD_60, job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } }], needs_answer: [] } });
  renderAt("/review");
  expect(await screen.findByText("Apply on company site")).toBeInTheDocument();
  expect(screen.getByText("Open").closest("a")).toHaveAttribute("href", "https://careers.x.com/a");
});
```

- [ ] **Step 2: Run them to confirm they fail.** `npx vitest run src/screens` → FAIL
- [ ] **Step 3: Implement `Home.tsx` and `Review.tsx`.**
- [ ] **Step 4: Run the tests.** `npx vitest run` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: home and review screens"`

---

### Task 13: Tracker and application detail

**Files:**
- Create: `frontend/src/screens/Tracker.tsx`, `frontend/src/screens/ApplicationDetail.tsx` (route `/tracker/:id`)
- Test: `frontend/src/screens/Tracker.test.tsx`

**Interfaces:**
- Consumes: `GET /api/applications?filter&q`, `GET /api/applications/{id}`, `POST /api/applications/{id}/status`
- Behaviour (mockup screen 3):
  - **Tracker:**
    - A search box (300 ms debounce), plus filter chips All / Replied / Interview / Failed with the counts.
    - Rows: logo, "title · company", status chips, relative time.
    - Tapping a row opens the detail.
  - **Detail:**
    - The job header, plus "Open job".
    - A timeline of events, newest first, with labels from `kind` and `source`. Examples: "Applied · manual", "Matched · naukri".
    - A "Set status" menu (Interview / Rejected / Offer). It's shown only when the status is `applied` or an outcome.

- [ ] **Step 1: Write the failing tests**

```tsx
test("filter chip refetches with filter param", async () => {
  const calls = mockFetch({ "/api/applications?filter=all&q=": LIST, "/api/applications?filter=interview&q=": { items: [], counts: LIST.counts } });
  renderAt("/tracker");
  await userEvent.click(await screen.findByText(/Interview/));
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/applications?filter=interview&q="]));
});
test("detail sets interview status", async () => {
  const calls = mockFetch({ "/api/applications/7": DETAIL_APPLIED, "POST /api/applications/7/status": { ...DETAIL_APPLIED, status: "interview" } });
  renderAt("/tracker/7");
  await userEvent.click(await screen.findByText("Set status"));
  await userEvent.click(screen.getByText("Interview"));
  expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "interview" }]);
});
```

- [ ] **Step 2: Run them to confirm they fail.** `npx vitest run src/screens/Tracker.test.tsx` → FAIL
- [ ] **Step 3: Implement both screens.**
- [ ] **Step 4: Run the tests.** `npx vitest run` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: tracker and application detail"`

---

### Task 14: Profiles and the More/Settings screens

**Files:**
- Create: `frontend/src/screens/Profiles.tsx`, `frontend/src/screens/ProfileEdit.tsx` (routes `/profiles/new` and `/profiles/:id`), `frontend/src/screens/More.tsx`, `frontend/src/screens/Pacing.tsx` (`/more/pacing`)
- Test: `frontend/src/screens/ProfileEdit.test.tsx`, `frontend/src/screens/Pacing.test.tsx`

**Interfaces:**
- Consumes: the profiles CRUD (Task 4), `GET/PUT /api/settings/portals/{portal}`, `GET/PUT /api/settings/app`, `POST /api/portals/{portal}/login-ok`
- Behaviour (mockup screens 4 and 6):
  - **Profiles list:** cards with the name and a one-line summary (locations · modes · keywords), plus a "+ New profile" button.
  - **Profile edit:**
    - Tag inputs (type, then Enter to add, × to remove) for keywords, block words, locations, company types and skip companies.
    - Multi-toggle pills for work mode (Remote/Hybrid/Office) and job type (Full-time/Contract).
    - Number inputs for experience min/max and "Posted within (days)".
    - A min-score slider.
    - An Auto-apply toggle, plus per-portal overrides (Naukri: Follow / Auto / Review; Workday: Follow / Auto / Review, default Review). Show the note "Applying arrives in the next update".
    - An email template textarea, with the hint "{role} {company} {matched_skills} {name}".
    - Save and Delete (with a confirmation sheet, not `window.confirm`).
    - On a 422, show the server's error message next to the form.
  - **More:** links to Pacing, Connections and About.
    - **Connections:** Naukri health, with a "I've logged in again" button that calls `login-ok`; Google shows the signed-in email.
    - The **Tailor resume** switch is shown disabled, labelled "Coming soon". The **Answer bank** row is shown disabled.
  - **Pacing:**
    - A Naukri / Workday segmented switch at the top.
    - Fields: scan every min–max (min), gap between applications min–max (s), daily apply cap, active hours start/end.
    - A global "Daily mail cap" below the switch.
    - Save calls PUT. On a 422 it shows the server message.

- [ ] **Step 1: Write the failing tests**

```tsx
test("profile save posts tag lists and modes", async () => {
  const calls = mockFetch({ "POST /api/profiles": { id: 1, ...NEW_PROFILE } });
  renderAt("/profiles/new");
  await userEvent.type(screen.getByLabelText("Name"), "Data Scientist · Pune");
  await userEvent.type(screen.getByLabelText("Keywords"), "Data Scientist{enter}GenAI{enter}");
  await userEvent.click(screen.getByText("Remote"));
  await userEvent.click(screen.getByText("Save"));
  const body = calls.find(c => c[0] === "POST")![2];
  expect(body.keywords).toEqual(["Data Scientist", "GenAI"]);
  expect(body.work_modes).toEqual(["remote"]);
});
test("pacing switch loads workday settings", async () => {
  const calls = mockFetch({ "/api/settings/portals/naukri": PS_DEFAULT, "/api/settings/portals/workday": PS_DEFAULT, "/api/settings/app": APP_DEFAULT });
  renderAt("/more/pacing");
  await userEvent.click(await screen.findByText("Workday"));
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/settings/portals/workday"]));
  expect(screen.getByLabelText("Daily apply cap")).toHaveValue(25);
});
test("pacing shows server validation error", async () => {
  mockFetch({ "/api/settings/portals/naukri": PS_DEFAULT, "/api/settings/app": APP_DEFAULT, "PUT /api/settings/portals/naukri": [422, { detail: "scan_min_minutes must be ≤ scan_max_minutes" }] });
  renderAt("/more/pacing");
  await userEvent.click(await screen.findByText("Save"));
  expect(await screen.findByText(/must be ≤/)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run them to confirm they fail.** `npx vitest run src/screens` → FAIL
- [ ] **Step 3: Implement the screens.**
- [ ] **Step 4: Run the tests.** `npx vitest run && npm run build` → PASS
- [ ] **Step 5: Commit**: `git commit -m "feat: profiles, pacing and more screens"`

---

### Task 15: Running on the Mac: entry point, launchd, setup guide, end-to-end check

**Files:**
- Create: `backend/jobapp/__main__.py`, `ops/com.jobapp.server.plist`, `docs/setup.md`, `scripts/set-secret.sh`
- Test: `tests/test_main_cli.py`

**Interfaces:**
- Produces:
  - `python -m jobapp serve`: runs uvicorn with `create_app()` on host `127.0.0.1`, port 8000, one worker. It refuses any other host (exit code 2, message "Only 127.0.0.1 is allowed").
  - `scripts/set-secret.sh <name>`: prompts without echo and stores the value via `uv run python -c "import keyring,getpass;keyring.set_password('jobapp', '<name>', getpass.getpass())"`. The names are `google_client_secret` and `session_secret`.
  - The launchd agent `com.jobapp.server`:
    - runs `caffeinate -i <repo>/.venv/bin/python -m jobapp serve`
    - `WorkingDirectory` = repo, `RunAtLoad` + `KeepAlive` true
    - `EnvironmentVariables` for `JOBAPP_OWNER_EMAIL`, `JOBAPP_PUBLIC_BASE_URL` and `JOBAPP_GOOGLE_CLIENT_ID`
    - logs to `data/logs/server.{out,err}.log`
  - **`docs/setup.md`**, in numbered steps:
    1. Install Tailscale (`brew install --cask tailscale`) on the Mac and the App Store app on the iPhone, signed in to the same account. Enable MagicDNS and HTTPS certificates in the admin console.
    2. `tailscale serve --bg 8000` and note the `https://<mac>.<tailnet>.ts.net` URL.
    3. Google Cloud: create a project, set up the OAuth consent screen as External, set **Publishing status: In production** (and explain why: Testing tokens expire after 7 days), and create an OAuth client of type Web with redirect URI `<ts URL>/auth/callback`.
    4. Store secrets with `scripts/set-secret.sh google_client_secret` and `scripts/set-secret.sh session_secret` (any long random string: `openssl rand -hex 32`).
    5. Fill in and load the launchd plist: `cp ops/com.jobapp.server.plist ~/Library/LaunchAgents/ && launchctl load ~/Library/LaunchAgents/com.jobapp.server.plist`.
    6. Log in to Naukri: `uv run python -m jobapp.portals.naukri.login`.
    7. On the iPhone, open the ts URL in Safari, sign in, then Share → Add to Home Screen.
    8. Energy settings: "Prevent automatic sleeping when the display is off". Also check that Chromium windows may stay open.

- [ ] **Step 1: Write the failing test**

```python
def test_serve_refuses_public_host(monkeypatch):
    from jobapp.__main__ import main
    assert main(["serve", "--host", "0.0.0.0"]) == 2
```

- [ ] **Step 2: Run it to confirm it fails.** `uv run pytest tests/test_main_cli.py -v` → FAIL
- [ ] **Step 3: Implement `__main__.py`, the plist template, `set-secret.sh` and `docs/setup.md`.**
- [ ] **Step 4: Run the full test suites.** `uv run pytest -v && (cd frontend && npx vitest run && npm run build)` → all PASS
- [ ] **Step 5: End-to-end check with the owner** (manual; the owner follows `docs/setup.md`):
  1. Opening the ts URL on the iPhone shows the Google sign-in. Signing in with a different Google account shows "Not allowed".
  2. Create the profile "Data Scientist · Pune" (keywords Data Scientist, Machine Learning, GenAI, LLM; Pune + Remote; Hybrid + Remote; Full-time; 2–5 yrs).
  3. Tap "Scan now". Within about 2 minutes, Review shows ranked Naukri cards no older than 3 days. Each card's "Open" opens the posting.
  4. Skip one card and Mark applied another. Tracker shows the applied one with an "Applied" chip and a timeline.
  5. Home shows "Online", "next scan in N min" (between 15 and 25), and Applied today = 1.
  6. Pause, then confirm Home shows Paused and "Scan now" is refused. Resume.
- [ ] **Step 6: Commit**: `git commit -m "feat: launchd service, setup guide"`
