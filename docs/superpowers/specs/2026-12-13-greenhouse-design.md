# Greenhouse: source and apply robot

Owner request (2026-12-13): add Greenhouse as a job source and a dedicated Greenhouse apply robot.
Most company-site jobs are spread over many systems; Greenhouse has a free, official public Job Board
API and a uniform application form, so it can be automated end to end.

## Decisions (owner)
- Email security code at submit: **read it from Gmail** (like the approved Workday verification links):
  read-only, only Greenhouse mail, only the code for that application.
- Default mode: **Review first** (`portal_auto_apply.greenhouse = false`); Queue all / per-portal Auto work as for Workday.
- Lever: not now.

## Goals
- Discover jobs from a list of Greenhouse boards (company board tokens) via
  `GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true` (EU boards: `boards-api.eu.greenhouse.io`).
- Grow the list like Workday's: auto-add a board when any job's apply link is a Greenhouse job; the owner adds
  or removes boards on a Profile → Greenhouse companies screen (paste a link or a token).
- Apply with a dedicated robot. Any Naukri / LinkedIn / careers / post job whose link is a Greenhouse job is
  handed to it (external_kind "greenhouse"), like Workday hand-offs.

## Non-goals / anti-goals
- No CAPTCHA solving or evasion, no stealth, no header spoofing. A visible challenge or a blocked submit stops
  the robot: the job fails with a clear reason and Take over is offered.
- No AI-written answers or cover letters. A required cover letter is not filled: the job asks the owner to apply.
- The Apify "Company careers" source is unchanged.

## Approaches considered
1. **Public Job Board API for discovery + questions; browser robot on the embed form (chosen).** The API lists
   every question (label, required, type, options, field names) before the browser opens, so unknown questions
   are asked up front; the embed URL `job-boards.greenhouse.io/embed/job_app?for={token}&token={id}` always
   serves Greenhouse's own form (company pages may redirect elsewhere).
2. Greenhouse's application POST API: needs the employer's API key. Not possible.
3. Generic form filler on whatever page the link opens: fragile, unknown fields. Rejected.

## Design
- **Data**: `greenhouse_companies` (id, name, token, api_host, source owner|auto, enabled, last_scan_at,
  next_scan_at, fail_streak, last_error, created_at; unique token+api_host). `PortalSettings` row "greenhouse":
  daily cap 10, gap 180–480 s, active hours as the owner's other portals.
- **URLs** (`portals/greenhouse/urls.py`): parse job links on `job-boards.greenhouse.io`, `boards.greenhouse.io`,
  `boards.eu.greenhouse.io`, `job-boards.eu.greenhouse.io`, `/{token}/jobs/{id}` and `/embed/job_app?for=&token=`
  → (token, job id, api host). `external_kind` returns "greenhouse" for these.
- **Discovery** (`portals/greenhouse/adapter.py`, portal "greenhouse", `details_inline`): each due board once
  every 6 h, 2–5 s apart, httpx with default headers; postings `portal_job_id = "{token}:{id}"`, title, company
  (board name), location.name, `updated_at`/`first_published` as posted_at, description from `content`
  (HTML unescaped and stripped). 404 → board disabled with "Not a Greenhouse board"; other errors back off like Workday.
- **Hand-off**: generalise the Workday-only hand-off to `HANDOFF_KINDS = ("workday", "greenhouse")`:
  `apply_portal`, `can_queue`, `queue_block`, `store_match`'s wanted map (`profile.auto_apply_for(kind)`), the
  portal job filter, the link check, and the queue kick after a scan.
- **Robot** (`apply(job, bank)`):
  1. Questions: `GET .../jobs/{id}?questions=true`. Standard fields: first/last name, email, phone from the
     answer bank / profile like Workday; resume uploaded byte-for-byte; LinkedIn URL from the bank. Every other
     question, location question and demographic question goes through the answer bank (existing
     `Question` kinds: text, choice with the API's options, multi-choice). Unknown required → `needs_answer`
     before any page opens. Optional unknown → left blank. Required cover letter → failed "Cover letter required".
  2. Open the embed URL in the "greenhouse" browser context; fill by field id; react-select combobox choices
     by visible option text; check boxes for multi-select; upload the resume file input.
  3. Submit; outcomes: confirmation ("Thank you for applying" / "Application submitted") → applied;
     security-code page → read the newest Greenhouse code mail since submit from Gmail (sender on
     greenhouse-mail.io / greenhouse.io, the company name in the mail), type it, confirm → applied;
     field errors → failed with the errors; visible CAPTCHA / blocked → failed + Take over; job closed → closed.
  4. Screenshot and stripped HTML on failure, as for Workday.
- **UI**: Profile → Greenhouse companies (list, add by link/token, enable/disable, remove), copied from
  Workday companies; portal name "Greenhouse" in filters and source cards; help guide section.

## Left to the builder
Exact selectors (from a saved public fixture of the embed form), retry pacing details, Gmail code regex.
