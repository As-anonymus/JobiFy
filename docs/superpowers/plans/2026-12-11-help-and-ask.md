# Help Page + Ask Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Add an in-app Help page that explains every screen, status and setting in plain words, with search. Add an **Ask** box that answers questions with the connected AI (Gemini), grounded in that guide. It can also answer about one of the owner's jobs, using only that job's status and history.

**Architecture:**
- The guide is a markdown file, `backend/jobapp/help/guide.md`. Each `## ` heading starts one section.
- The backend serves the parsed sections. `POST /api/help/ask` builds a prompt from the guide (plus, optionally, one job's safe context) and calls the existing `ai.configured_client(session).complete(system, user)`.
- The frontend Help screen searches sections locally. Ask falls back to search when no AI is connected.

**Spec:** the owner approved in chat on 2026-12-11. Option "both": a Help page and an Ask chatbot (Gemini free tier). Ask may answer about the owner's jobs using status and history only: never the answer bank, resume or emails. The owner wants it to "tell me about queries, a feature, or how a section works".

## Global Constraints
- **The guide is accurate to the code as it is now.** Write it by reading the code and the specs in `docs/superpowers/specs/` and `docs/superpowers/plans/`. Wherever a later plan changed an earlier spec, the later plan wins.
  - The wording is plain, second person ("you"), with short paragraphs. Each section is about 40–150 words. Aim for roughly 35–50 sections.
  - Cover:
    - **Main screens:** Home (Sources carousel, Automation, Pause), Review (segments, Apply, Skip, card warnings such as "Sent back" and "Easy Apply not confirmed yet"), Tracker (board/list, Upcoming, Mail tracker), Job details.
    - **Take over:** on Naukri, LinkedIn and Workday, and on company sites (Allow, resume attached, I submitted it).
    - **Status and chip glossary:** every status and chip label the UI shows.
    - **Profile and settings:** Profile hub, Search profiles (keywords, score, auto-apply), Pacing (active hours, caps, gaps), Answer bank, Resume versions and tailoring, Workday companies, Connections (Gmail read/send, AI key, Apify), Push notifications.
    - **Sources:** Naukri search, recommendations and Neo picks, invites; LinkedIn Easy Apply, the link check and its daily limit; Workday discovery; the Apify sources.
    - **Recruiter emails:** the switch, templates, follow-up after N days, the cap, the weekday window, replies.
    - **Limits and safety:** daily caps, CAPTCHA and OTP stop-and-hand-over, the hidden Chrome windows.
    - **Questions people ask:** "Why didn't my job apply?", "Why no questions?", "Why is it still in Review?".
  - **Leave out:** secrets, key names, internal file paths and code identifiers.
- **Job context sent to the AI** is limited to:
  - job title, company, portal label and found-via label;
  - status, last_error;
  - `link_checked` (bool) and `external_kind`;
  - the 20 most recent events, as (kind, source, detail, date).

  **Never send:**
  - the answer bank, pending question answers, the resume or tailoring content;
  - any mail content, mail addresses or Gmail data;
  - the job description beyond its first 600 characters;
  - salary expectations.

  Event details of kind `answered` are dropped, because they may hold answers.
- **Prompt rules (system prompt):**
  - Answer only from the guide and the job context.
  - If the guide doesn't cover it, say so and point to the closest section.
  - At most about 120 words, plain words.
  - Never claim to take actions.
  - End with `Sections: <ids>`. The server parses that line into `sources` and strips it from the answer.
- **Limits:**
  - question 1–500 characters (422 outside that);
  - at most 30 asks per rolling hour, in memory; over the limit is 429 "Too many questions — try again in a bit";
  - no AI connected is 409 with `ai.CONNECT_AI_HINT` (or the existing hint constant in `api/connections.py`);
  - `AIAuthError` is 502 "AI key rejected — check Profile → Connections";
  - any other `AIError` is 502 with its message.
- **Privacy:** never log the question or answer text. Logging the length and the outcome is fine. Owner-only routes (`require_owner`, like the other API routers).
- **Commits:** `git commit -m ... -- <paths>`, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Leak-grep `<owner-email>|<owner-phone>|<first-name>|<last-name>`. No push.

## Review Focus
1. **The model ignoring the "Sections:" format** must still return the answer with `sources: []`. Test `test_answer_without_sections_line`.
2. **An `app_id` of another status, or a missing one:** 404 for missing; any status is allowed. Test `test_ask_unknown_app_404`.
3. **Sensitive data never in the prompt:** the answer bank text, an `answered` event's detail and a mail address are absent from the captured prompt. Test `test_job_context_excludes_sensitive`.
4. **A search with no matches** shows "No help matches — try Ask" (frontend). Test it.
5. **Ask while offline or erroring** keeps the question in the box and shows the error. Test it.

---

### Task 1: Help guide, API and screen

**Files:**
- **Create:**
  - `backend/jobapp/help/__init__.py`;
  - `backend/jobapp/help/guide.md`;
  - `backend/jobapp/help/guide.py`, containing `Section(id, title, body)`, `load_sections() -> list[Section]` (cached; id = slug of the title) and `job_context(app) -> dict`;
  - `backend/jobapp/api/help.py`, with `GET /api/help` → `{"sections": [{id, title, body}]}` and `POST /api/help/ask {question: str, app_id: int|None}` → `{"answer": str, "sources": [id]}`.
  - Make sure `guide.md` ships: it is read with `importlib.resources` or a path relative to the module.
- **Modify:** `backend/jobapp/main.py` (include the router).
- **Create:** `frontend/src/screens/Help.tsx` and `Help.test.tsx`, at route `/help`.
  - Search box: filters sections by title and body, case-insensitive. Each section collapses (title row, tap to expand). `?topic=<id>` opens and scrolls to that section.
  - **Ask** card at the top:
    - a textarea (placeholder "Ask how something works…") and an Ask button;
    - the answer shows below with links to its source sections;
    - while asking, the button reads "Asking…";
    - on 409, show "Ask needs an AI key (Profile → Connections). Showing matching help instead." and put the question into the search box.
  - `?app=<id>`: a chip "About: {company} – {title}" (from `GET /api/applications/{id}`) that sends `app_id` with the question. It can be removed.
- **Modify** to add entry points:
  - ProfileHub: a "Help & questions" row → `/help`.
  - The JobDetails screen: an "Ask about this job" link → `/help?app={id}`.
  - Home, Review and Tracker headers: a small "?" icon button (aria-label "Help") → `/help`.
- **Tests:**
  - `tests/test_help.py`: the sections parse; there are at least 30 sections and every one has a body; the ask flow with a fake AI client (monkeypatch `configured_client` or inject `app.state.ai_http` with an `httpx.MockTransport`); plus the Review Focus tests.
  - The frontend tests listed above.

- [ ] **Step 1: Write the failing tests.**
  - Backend:
    - `test_sections_parse_and_cover_core_topics` (titles include Review, Tracker, Take over, Recruiter emails, Answer bank, Pacing);
    - `test_ask_returns_answer_and_sources`;
    - `test_answer_without_sections_line`;
    - `test_ask_without_ai_is_409`;
    - `test_ask_rate_limited_429`;
    - `test_ask_unknown_app_404`;
    - `test_job_context_excludes_sensitive`;
    - `test_question_length_422`;
    - `test_ai_auth_error_502`.
  - Frontend:
    - search filters;
    - `?topic` opens a section;
    - Ask shows the answer and its source links;
    - 409 falls back to search;
    - an error keeps the question;
    - `?app` sends `app_id`;
    - no matches shows the hint.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Write `guide.md` from the code and specs, then the API and the screen.
- [ ] **Step 4:** Run `.venv/bin/pytest -q` (full suite green) and `cd frontend && PATH=$HOME/.local/node/bin:$PATH npx vitest run` (green). Then build: `cd frontend && PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`.
- [ ] **Step 5:** Commit: `feat(help): Help page with search and an Ask box grounded in the guide`.
