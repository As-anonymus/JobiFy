# Resume check (ATS score, suggestions, AI chat editor) — design

Date: 2026-12-21 · Target release: 1.17.0

## Why
The owner wants to know how well their resume would get through applicant tracking systems, see what to change, and
have the AI make those changes — then either use the result in the app (the robots upload it) or download it.

## What the owner decided
- A new **Resume** tab with two modes, both showing a score:
  - **General**: format and structure, no particular job.
  - **Against a job**: pick one of the app's jobs, or paste a job description.
- A collapsible **"What we read from your resume"** panel.
- An **interactive chat** where the owner asks the AI for changes.
- When done: **Update** (becomes the resume in the app) or **Export** (download the PDF).
- Approach 1 (below): the AI edits a structured draft and the app renders it.

## Goals
- A stable, explainable score out of 100 that is the same every time for the same resume and job.
- Concrete fixes, each tied to a check or a missing keyword.
- Chat edits that never invent experience, shown with what changed, with undo.
- Update = a new resume version made the default, so the robots upload it from then on.

## Non-goals
- Keeping the original PDF's visual design (the draft uses the app's existing one-page template).
- An AI-generated score.
- Saving chats across server restarts.
- Cover letters (still never).

## Anti-goals (failure even if it "works")
- The AI adds employers, titles, dates, degrees, skills, tools or numbers the owner never had or said.
- The robots start uploading a changed resume without the owner pressing Update and confirming.
- v1 (the uploaded original) is modified or deleted.

## Approaches considered
1. **AI edits a structured draft; the app renders it (chosen).** Each chat turn returns the whole resume as the
   existing `ResumeDoc` JSON; the server truth-checks it, renders the PDF with `templates/resume.html`, rescores and
   diffs it. Reuses tailoring end to end. Trade-off: the app's template look, not the owner's original design.
2. **Suggestions only, the owner edits in Word and uploads again.** Keeps their design but the AI doesn't make the
   changes, which the owner asked for.
3. **Edit the original PDF directly.** Dropped: PDFs don't hold editable text; fragile.

## Design

### Score — `backend/jobapp/ats.py` (new, no AI)
`check(text: str, doc: ResumeDoc | None) -> list[Check]` where `Check = {key, label, status: pass|warn|fail,
points, max_points, fix: str | None}`. The format score is the sum of the check scores (out of 100). Checks:

| Check | Max | Pass rule (builder may tune thresholds) |
|---|---|---|
| Text is readable | 20 | extracted text ≥ 150 words (scanned/image PDF fails, with fix "save as a text PDF") |
| Contact details | 15 | email + phone found; LinkedIn URL is a warn if missing |
| Standard headings | 20 | Experience, Education, Skills found (synonyms OK: Work History, Technical Skills…); Summary optional |
| Dates on roles | 10 | each experience item has a recognisable date range |
| Results with numbers | 15 | ≥ 40% of experience bullets contain a number or % |
| Length | 10 | 350–900 words and 1–2 pages |
| Parser-safe layout | 10 | no signs of columns or tables (builder's call on the heuristic, e.g. many very short lines / text order) |

- **Job mode:** score = 60% keyword coverage + 40% format score. Coverage uses `fit.job_skills(job)` and the same
  matching as `fit.fit_for`; it returns matched and missing skills. A pasted description becomes a light job-like
  object (title optional, description = pasted text, ≤ 8000 chars).
- Missing keywords are listed with the fix "add it if you really have it".

### What we read — the collapsible panel
- Shown from the server: name and contact lines found, sections found with their items (heading, dates, number of
  bullets), skills detected (`skills.skills_in`), word count, page count, and "Show raw text" (the text `pypdf`
  extracted, i.e. what an ATS parser would roughly see).
- For v1 (no `content_json`) the sections come from a heading/date heuristic over the text; no AI is needed.

### Suggestions
- The failed and warn checks and missing keywords are always shown (free).
- **"Get AI suggestions"** button: one AI call returns ≤ 8 specific suggestions grounded in the resume (and the
  job). Each suggestion has **"Ask AI to do this"**, which sends it as a chat message.

### Chat editor
- A session lives in memory on the server (like tailor drafts): `id`, base version, mode/job, history of `ResumeDoc`s,
  the owner's messages, and the current PDF. TTL 60 minutes, at most 5 sessions.
- Start: from the chosen version's `content_json` if it has one; otherwise the first turn turns the resume text into
  a `ResumeDoc` under the tailoring rules (only facts in the resume).
- Each turn: the owner's message (≤ 2000 chars, ≤ 30 turns) → AI reply JSON `{"reply": "<one or two sentences>",
  "resume": <ResumeDoc>}`. The prompt rules: use only facts in the original resume **or stated by the owner in this
  chat**; keep name and contact exactly; one page. Sent each turn: rules, original text, current doc, the owner's
  earlier messages (facts), the new message — not the whole transcript.
- The server then:
  1. parses the reply (bad JSON → `INVALID_REPLY`, the draft is unchanged);
  2. runs `tailor.unsupported` against the original text plus the owner's chat messages → warnings;
  3. renders the PDF and warns `LONGER_THAN_ONE_PAGE` if it is longer;
  4. rescores and returns the new score, the checks, `changed_bullets` against the previous doc, the reply, and the
     warnings.
- **Undo** drops the last doc. **Reset** goes back to the start.
- The AI is the one the owner configured (cloud or local). There is the same "connect AI" / "choose a model" hint as
  tailoring.

### Update / Export
- **Export**: download the current draft PDF (`Content-Disposition: attachment`).
- **Update**: confirm dialog "Robots will upload this resume from now on" → save as a new `ResumeVersion` (label
  "Edited in Resume check" or "… for <job>"), with `content_json`, the PDF bytes exactly as previewed, provider and
  model; then make it the default (`resume_versions` set-default logic). This is idempotent per session state, like
  `save_draft`. If there are truth warnings, the dialog lists them first.

### API (all owner-only, under `/api/resume-check`)
- `POST /score` `{version?: int, job_id?: int, job_text?: str}` → `{score, format_score, coverage?, checks[], matched[], missing[], extracted{…}}`
- `POST /suggest` (same body) → `{suggestions: [{title, detail}]}`
- `POST /chat` `{version?, job_id?, job_text?}` → `{session_id}`; `POST /chat/{id}` `{message}` → turn result above
- `POST /chat/{id}/undo`, `POST /chat/{id}/reset`, `GET /chat/{id}/pdf?download=1`, `POST /chat/{id}/update` → `{number}`
- `DELETE /chat/{id}`

### Frontend — `frontend/src/screens/ResumeCheck.tsx`
- A 6th tab **Resume** (`/resume`, lucide `FileCheck` icon). The owner asked for a tab.
- Top: resume version picker (default preselected) and General | Against a job toggle (job search picker + "Paste a
  description").
- A score ring with the format score, plus coverage in job mode, then the checks list (pass/warn/fail with fix) and
  missing keywords.
- A collapsible "What we read from your resume".
- Suggestions, then the chat panel (messages, input, Undo/Reset), a draft preview (PDF link + what changed + warnings),
  then the **Update** and **Export** buttons.
- Profile › Resume versions links here.

## Constraints
- Owner-only endpoints. The server binds 127.0.0.1. The AI key is never logged.
- The resume text goes only to the AI provider the owner configured (as tailoring does today).
- v1 is never modified. Robots keep uploading whatever version is default, byte for byte.
- Tests: `tests/test_ats.py` (checks and score), `tests/test_resume_check_api.py` (a fake AI client: turn, truth
  warning, undo, update sets default, expired session), and `ResumeCheck.test.tsx`.
- Release 1.17.0 through the normal release flow (CHANGELOG, push to JobiFy main + windows-support).

## Left to the builder
The exact thresholds and synonyms, the layout heuristic, the section heuristic for v1, the job picker's source query,
and the visual styling, within the existing app styles.

## Calls I made (for the owner to check)
- Resume is a 6th bottom tab, not inside Profile.
- Job mode is weighted 60% keywords / 40% format.
- Update is allowed with truth warnings, but they are listed in the confirm dialog.
- Chats are lost on restart; they last 60 minutes.
