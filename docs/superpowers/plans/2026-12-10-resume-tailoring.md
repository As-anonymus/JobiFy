# Per-job Resume Tailoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** On any job, the owner can generate an AI-tailored resume, preview the PDF with the changes highlighted, and save it as a numbered version. Applications to that job then upload that version.

**Design.** Owner-approved on 2026-12-10. Because of the token budget, the design is written here rather than in a separate spec.
- **AI provider.** One active provider: `openai`, `gemini` or `xai`.
  - The key is stored in Keychain under `ai_key`. It is never echoed back, logged, or put in a URL.
  - `AppSettings` gains `ai_provider: str|None` and `ai_model: str|None`.
  - Profile › Connections: choose provider, paste key, then **Load models**. This calls the provider's list-models endpoint, so model names are never hard-coded; the owner picks one. **Test** sends a one-line prompt.
  - All calls use `httpx` with system trust (`jobapp.tls`). No SDKs.
  - Endpoints:
    - OpenAI: `https://api.openai.com/v1/chat/completions` and `/v1/models` (Bearer).
    - xAI: `https://api.x.ai/v1/chat/completions` and `/v1/models` (Bearer, OpenAI-compatible).
    - Gemini: `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` and `/v1beta/models`, with the `x-goog-api-key` header, never `?key=`.
- **Prompt.** `AppSettings.tailor_prompt: str|None`. When it's null, `DEFAULT_TAILOR_PROMPT` applies; see Task 2 for the exact text. The owner edits it in Profile › Resume. In the Tailor screen the prompt can be edited for one run, and **Save as default** stores it.
- **Versions.** New table `ResumeVersion`:
  - `id`, `number` (unique, 1..n), `label`
  - `job_id` (nullable FK)
  - `created_at`
  - `provider`, `model`, `prompt`
  - `content_json` (structured resume)
  - `pdf_path`
  - `is_default`

  v1 is seeded at startup from `settings.resume_path`. Its `pdf_path` is the original file and `content_json` is null. v1 cannot be deleted. Exactly one row has `is_default=True`, which is v1 initially.

  Tailored PDFs are stored at `data/resume/versions/v<number>.pdf`.
- **Which file an application uploads.** `resume_for(session, job_id) -> Path` returns:
  1. the newest version with this `job_id`, if one exists;
  2. otherwise the default version's `pdf_path`;
  3. otherwise `settings.resume_path`.

  Workday and LinkedIn adapters call it instead of reading `settings.resume_path`. **Naukri applies with the resume stored on the owner's Naukri profile, so tailoring does not change Naukri applications.** The UI says so on Naukri jobs.
- **Generation.**
  1. Extract the original's text once with `pypdf`, a new dependency.
  2. Call the provider. The system prompt is the tailoring prompt; the user message carries the resume text and the job description, and asks for JSON matching `ResumeDoc`.
  3. Validate the JSON.
  4. Render it to a one-page A4 PDF via the HTML template and Playwright `page.pdf()`, using a headless context that is separate from the portal profiles.

  A **draft** lives in memory with a 30-minute TTL until it is saved or discarded. Nothing is sent to the AI until Generate is tapped.
- **Truth check.** `unsupported(original_text, doc) -> list[str]`: numbers, years, `%` figures and capitalised multi-word names in the tailored text that don't appear in the original, case- and space-insensitive. The preview shows these as warnings. Changed bullets are highlighted against the original text by fuzzy matching (difflib ratio < 0.9 = changed).

## Global Constraints
- **Secrets.** The AI key lives only in Keychain (`config.set_secret("ai_key", ...)`, following the Apify token pattern in `api/connections.py`). It never appears in responses, logs, exceptions or fixtures. Errors are mapped to safe messages: `AI key rejected`, `AI provider error (<status>)`, `AI took too long`. Request timeout: 90 s.
- **Original resume.** The original resume file is never modified. A tailored PDF is uploaded byte-for-byte as rendered.
- **Pages.** `ResumeDoc` must render to exactly one A4 page. If it overflows, retry the layout once with the font stepped down (10.5pt → 9.5pt). If it still overflows, return the draft with the warning `Longer than one page`.
- **Endpoints.** All endpoints are owner-only (`require_owner`), like the others.
- **Commits.** Use explicit paths (`git commit -- <paths>`). Each commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push. Don't touch `data/jobapp.db` in tests; `migrate.py` adds new columns and tables automatically.

## Review Focus
1. The key must never leak: not in GET responses, not in error text (including provider error bodies that echo it), and not in a Gemini URL. (Task 1 test.)
2. Model output that isn't valid JSON, or doesn't match `ResumeDoc`, produces the clean error `AI reply wasn't a valid resume — try again`, never a 500. (Task 2 test.)
3. Deleting a version that is the default, or that is attached to a queued job, makes `resume_for` fall back to the default (and v1 becomes the default again). v1 itself can't be deleted. (Task 1 test.)
4. A saved version for job A is never uploaded for job B. (Task 1 test.)
5. A draft that has expired, or belongs to another job, can't be saved. The response is 410 `Draft expired — generate again`. (Task 2 test.)

---

### Task 1: Versions, `resume_for`, AI provider client and connection
**Files:**
- `models.py`: `ResumeVersion`, plus the `AppSettings` fields `ai_provider`, `ai_model` and `tailor_prompt`.
- New `backend/jobapp/resume_versions.py`: `seed_v1`, `resume_for`, `delete_version`, `set_default`.
- New `backend/jobapp/ai.py`: `AIClient` with `list_models() -> list[str]` and `complete(system, user) -> str`; `AIAuthError` and `AIError`.
- `api/connections.py`: an `ai` block in GET (provider, model, connected), plus `PUT /api/connections/ai` `{provider, key?, model?}`, `DELETE /api/connections/ai`, `GET /api/connections/ai/models` and `POST /api/connections/ai/test`.
- New `api/resume_versions.py`: `GET /api/resume/versions`, `GET /api/resume/versions/{n}/pdf`, `POST /api/resume/versions/{n}/default`, `DELETE /api/resume/versions/{n}`.
- Workday and LinkedIn adapters: use `resume_for`.
- `main.py`: call `seed_v1` at startup.

**Tests:**
- `test_seed_v1_idempotent`
- `test_resume_for_prefers_job_version_then_default`
- `test_job_version_not_used_for_other_job`
- `test_delete_default_falls_back_to_v1`
- `test_v1_undeletable`
- `test_ai_key_never_in_responses_or_errors`: the provider mock echoes the key in its error body.
- `test_gemini_key_in_header_not_url`
- `test_list_models_per_provider`, using `httpx.MockTransport`.
- An adapter test confirming that Workday uploads the `resume_for` path.

Run the full pytest suite, then commit `feat(resume): versions and AI provider connection`.

### Task 2: Tailoring engine and API
**Files:**
- New `backend/jobapp/tailor.py`:
  - `ResumeDoc`, a pydantic model: `name`, `contact: list[str]`, `summary: str|None`, `sections: list[Section{title, items: list[Item{heading, subheading?, dates?, bullets: list[str]}]}]`.
  - `extract_text(pdf) -> str`
  - `build_messages(prompt, resume_text, job) -> (system, user)`
  - `parse_doc(reply) -> ResumeDoc`, which tolerates a fenced ```json block.
  - `unsupported(...)` and `changed_bullets(...)`
  - `async render_pdf(doc, browser) -> bytes`
- New `backend/jobapp/templates/resume.html`: a plain, ATS-friendly single-column layout with real text and no images or tables.
- New `api/tailor.py`:
  - `POST /api/jobs/{app_id}/tailor` `{prompt?}` → `{draft_id, warnings, changed: [...], pdf_url}`
  - `GET /api/tailor/drafts/{id}/pdf`
  - `POST /api/tailor/drafts/{id}/save` → `{number}`
  - `DELETE /api/tailor/drafts/{id}`
  - `PUT /api/resume/prompt` `{prompt|null}`, where null resets to the default.
- `pyproject.toml` (or requirements): add `pypdf`.

**`DEFAULT_TAILOR_PROMPT` (exact):**
```
You tailor a resume to one job description. Rules:
1. Use ONLY facts in the resume. Never add employers, titles, dates, degrees, certifications, skills, tools or numbers that are not in it.
2. You may reorder sections and bullets, reword bullets to use the job description's terms where they are true, cut less relevant bullets, and rewrite the summary.
3. Keep it to one page: at most 4 bullets per role, each under 30 words.
4. Keep the candidate's name and contact details exactly as given.
Return only JSON in this shape: {"name": str, "contact": [str], "summary": str, "sections": [{"title": str, "items": [{"heading": str, "subheading": str, "dates": str, "bullets": [str]}]}]}
```

**Tests:**
- `test_parse_doc_accepts_fenced_json`
- `test_invalid_reply_gives_clean_error`
- `test_unsupported_flags_new_numbers_and_names`
- `test_changed_bullets`
- `test_render_pdf_one_page`, marked `browser`; check with pypdf that the result is one page.
- `test_expired_or_foreign_draft_410`
- `test_save_creates_next_number_with_job_id`
- `test_generate_requires_ai_connection`: returns 409 `Connect an AI provider in Profile › Connections`.

Run the full pytest suite including the browser tests, then commit `feat(resume): AI tailoring with preview drafts`.

### Task 3: Frontend
**Files:**
- `ProfileHub.tsx`: an AI provider row with provider select, key field, Load models, model select, Test and Disconnect.
- New `screens/ResumeVersions.tsx` (route `/profile/resume`):
  - the versions list (number, label or job title, date, Default badge, View, Make default, Delete);
  - the default-prompt editor with Reset.
- `JobDetails.tsx`: a **Tailor resume** action opening a new `TailorSheet.tsx`:
  1. editable prompt, prefilled;
  2. Generate, with a spinner and a "Usually 10–40 s" note;
  3. the preview: a PDF `<iframe>` of the draft, the warnings list, and changed bullets;
  4. Save as version, Regenerate, Discard, and Save prompt as default.

  On a Naukri job, show this note: "Naukri uses the resume on your Naukri profile; this version is used for Workday and LinkedIn applications."
- `api/*.ts` hooks for these.

**Tests (vitest):**
- the AI row never renders a stored key;
- the Tailor flow goes generate → preview → save, then the versions list shows the new version;
- Naukri jobs show the note;
- a 409 shows the connect hint.

Run vitest and the build, then commit `feat(resume): tailoring UI and versions screen`.

### Task 4: Live check (controller)
- [ ] The owner connects a provider. Tailor one real job, check the PDF and warnings, and save it as v2.
- [ ] Dry-run a Workday or LinkedIn apply as far as the review page, and confirm that v2 is the file attached.
- [ ] Deploy.
