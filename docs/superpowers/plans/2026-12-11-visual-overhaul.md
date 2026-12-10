# Visual Overhaul ("Phase 1.5") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Build the dark-first, "alive" redesign described in the spec. It covers the design system, the navigation shell, Home's dashboard sections, restyled Review/Tracker/Profile screens with a Kanban board, and a new Analytics page. Every metric uses real data only.

**Spec:** `docs/superpowers/specs/2026-12-10-visual-overhaul-design.md`. It is binding, including its builder-check answers 1–8. Every task brief names the spec sections it implements; read those sections in full.

**Architecture:** Restyle in place (spec, Approach 1). Extend the CSS variables in `frontend/src/theme.css` into dark and light token sets. Add new presentational components under `frontend/src/components/`. Backend additions are read-only aggregates, plus a pause flag per source.

**Tech:** React/Vite PWA and vitest; FastAPI and SQLAlchemy. New frontend dependencies are only `lucide-react` (named imports) and `@fontsource-variable/inter`, latin subset only, bundled and self-hosted. No chart or UI-kit library.

**Order note (owner, 2026-12-11):** this plan runs before per-job resume tailoring.

## Global Constraints
- **No mock or sample data.** A metric with no data shows "—" or an empty state.
- **No behaviour regressions.** Every existing test still passes. Port tests where markup changes; never delete a test's assertion of behaviour.
- **Accessibility and theming:**
  - WCAG AA (text ≥ 4.5:1) in both themes. Extend the existing contrast test to the new tokens.
  - Touch targets are at least 44 px on the phone.
  - All motion respects `prefers-reduced-motion`.
- **Bundle budget:** JS+CSS may grow by at most **+90 KB gzip** over the build at the plan's base commit. Fonts are counted separately, with a limit of ≤ 50 KB woff2. Each frontend task reports the gzip delta.
- **No third-party runtime calls.** Fonts, icons and charts are all bundled.
- **Backend:** new endpoints are owner-only (`require_owner`). `migrate.py` adds columns and tables. Never touch `data/jobapp.db` in tests.
- **Commits:** explicit paths (`git commit -- <paths>`). End each message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge or push.
- **Verify:**
  - `.venv/bin/pytest -q`
  - `cd frontend && PATH=$HOME/.local/node/bin:$PATH npx vitest run`
  - `PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`

## Review Focus
1. **Per-source pause.** Pausing a source stops both its scans and its applies. Resuming restores both. The global pause still overrides. (Task 1 tests.)
2. **Metrics with no history.** Before any `ScanLog` exists, the scan-based numbers are null, and the UI shows "—" rather than 0. (Task 1 and Task 3 tests.)
3. **Local days.** Day bucketing uses the owner's timezone (`settings.timezone`), not UTC. An event at 00:30 IST counts on that IST day. (Task 1 test.)
4. **Kanban moves.** A drag is accepted only along `NEXT` transitions. A refused drop leaves the card where it was, and any move can be undone. (Task 4 test.)
5. **Theme toggling.** Dark, Light and System switch live and persist. A missing or garbage `localStorage` value falls back to Dark. (Task 2 test.)

---

### Task 1: Backend aggregates and per-source pause
**Spec:** "Backend additions"; builder-check answers 1–4, 6 and 7.

**Files:**
- `models.py`: `ScanLog(id, portal, at, stats JSON)`, `PortalState.paused: bool = False`, `AppSettings.owner_name: str = ""`.
- `scanner.py`: write a `ScanLog` row at the end of every `run_scan` that ran (not when skipped), and prune rows older than 30 days. Skip a source when `PortalState.paused` is set.
- `apply_queue.py`: skip a paused portal (`gate()`), with the reason "Paused".
- `api/home.py`: add `metrics`, `series`, `today`, `last_synced_at` and `owner_name` (when `owner_name` is empty, fall back to the first word of the first profile's name).
- New `api/activity.py`: `GET /api/activity?limit=30` (max 100).
- New `api/analytics.py`: `GET /api/analytics?weeks=4|12`. Any other value returns 422.
- `api/settings.py`: `POST /api/portals/{portal}/pause` and `/resume` (204 for any portal in `PORTALS + SOURCE_PORTALS`, otherwise 404), plus `owner_name` in the settings GET and PUT.

**Response shapes**

`/api/home` additions:
```
metrics: {total_applied:int, matches_7d:int, replies_7d:int, interviews:int,
          prev:{matches_7d:int, replies_7d:int, applied_7d:int, interviews_7d:int}, applied_7d:int, interviews_7d:int}
series:  {applied:[14 ints], matches:[14], replies:[14], interviews:[14]}   # oldest first, local days
today:   {scanned:int|null, matched:int|null, applied:int}                  # null before the first ScanLog
last_synced_at: datetime|null      # newest ScanLog.at
portals[].paused: bool             # in the existing worker-portal list
```

`/api/activity` items:
```
{id:str, at:datetime, kind:str, text:str, app_id:int|null, portal:str|null}
```

`/api/analytics`:
```
{weeks:int, since_scanlog:date|null,
 per_week:[{week_start:date, applied:int, replies:int}],
 rates:{reply:float|null, interview:float|null, offer:float|null},
 prev_rates:{reply, interview, offer},
 sources:[{label:str, found:int|null, matched:int, applied:int, replies:int, interviews:int}]}
```
Rates use the applied-in-range cohort, as in builder-check answer 4. A rate is null when nothing was applied.

**Tests:**
- `test_scanlog_written_and_pruned`
- `test_paused_source_skips_scan_and_apply`
- `test_global_pause_overrides_source_resume`
- `test_home_metrics_and_14_day_series_local_days`, including an event at 00:30 IST
- `test_today_scan_counts_null_before_first_scanlog`
- `test_activity_merges_events_and_scans_newest_first_limit`
- `test_analytics_cohort_rates_and_prev_period`
- `test_analytics_rejects_other_weeks`
- `test_owner_name_fallback`
- `test_pause_routes_owner_only_and_404_unknown`

Commit: `feat(overhaul): dashboard aggregates, activity, analytics, per-source pause`.

### Task 2: Design system and app shell
**Spec:** goals 1, 2 and 8; Constraints.

**Files:**
- `theme.css`: token sets for `[data-theme=dark]` (the default) and `[data-theme=light]`, using the spec palette. Restyle the base components (cards, buttons, chips, inputs, sheets, segmented control) on the tokens, and add the motion utilities.
- `main.tsx` / `App.tsx`: apply the theme from `localStorage["theme"]` (`dark`, `light` or `system`, default `dark`) before first paint. The theme follows `prefers-color-scheme` when set to `system`.
- New components:
  - `Sidebar.tsx`: ≥900 px, collapsible, with the collapse state in `localStorage`, badges, and the owner block.
  - `TabBar.tsx`: rework to 5 items (Home, Review, Tracker, Analytics, Profile) with Lucide icons.
  - `Skeleton.tsx`, `EmptyState.tsx`, `ErrorState.tsx`.
  - `ThemeControl.tsx`: a segmented Dark / Light / System control. It lives on ProfileHub in Task 4; for now it is mounted only in its test.
- A placeholder `/analytics` route, rendered with `EmptyState` until Task 5.
- Inter through `@fontsource-variable/inter`, latin subset only.
- Replace every "Loading…" with `Skeleton`.

**Tests:**
- Theme persistence and the garbage-value fallback.
- The sidebar renders at ≥900 px, the tab bar below that.
- Collapse is remembered.
- The tab bar has 5 items with accessible names.
- The contrast test covers both token sets.
- `Skeleton` is announced (`aria-busy`).

Report the gzip delta. Commit: `feat(overhaul): dark-first design system and navigation shell`.

### Task 3: Home dashboard
**Spec:** goal 3, in full.

**Files:**
- `screens/Home.tsx`, laid out in the spec's order.
- New components:
  - `MetricCard.tsx`, using `Sparkline.tsx` (hand-written SVG, with a visually hidden table);
  - `PipelineBar.tsx`, with tap-select and tooltip; a second tap navigates to `/tracker?group=<status>`;
  - `AutomationOverview.tsx` and `SourceCard.tsx`: monogram plus colour, health, scanning state, cap bar (apply portals only), last scan, next-scan countdown, Scan now (apply portals only, matching today's rule), and per-source Pause/Resume;
  - `ActivityFeed.tsx`: new items slide in;
  - `RecommendedJobs.tsx`, using `MatchRing.tsx`.
- `api/*.ts`: hooks for the Task 1 endpoints. The activity feed polls every 30 s, the same as Home.

**Tests:**
- Metric cards show "—" for null values and show the change arrow and percentage.
- Change uses "+N this week" for Total applications.
- Pipeline second tap navigates.
- The source card's Pause calls the route and shows "Paused".
- The cap bar is shown only for apply portals.
- Activity renders the server text and links to `/job/:app_id`.
- Recommended shows the top 3 by score with Apply following `applyKind`.
- The bell scrolls to Needs you.

Report the gzip delta. Commit: `feat(overhaul): Home dashboard`.

### Task 4: Review, Job details, Tracker board, Profile settings
**Spec:** goals 4, 5 and 7, and builder-check answer 5.

**Files:**
- `Review.tsx` and `JobCard.tsx`: restyle with `MatchRing`, matched skills, salary and experience. Keep the search-bar filter icon and the filter sheet as they are.
- `JobDetails.tsx`: add a **"Why this matches"** block covering score, matched keywords, matched profile, and a generated sentence.
- `Tracker.tsx`: the list restyle, plus a new `KanbanBoard.tsx` at ≥900 px. HTML5 drag; drops allowed only along `NEXT`, with disallowed columns dimmed; toast plus Undo. A List/Board toggle remembered in `localStorage`.
- `ProfileHub.tsx`: a Settings group containing `ThemeControl` inline, the Owner name field, and links to Pacing, Connections and Workday companies.

**Tests:**
- Port the existing tests.
- Kanban accepts a `NEXT` move and refuses others (the card stays), and Undo restores the card.
- The toggle is remembered.
- Owner name saves.
- "Why this matches" renders from the card data.

Report the gzip delta. Commit: `feat(overhaul): restyled Review/Tracker/Profile, Kanban board`.

### Task 5: Analytics page
**Spec:** goal 6.

**Files:**
- `screens/Analytics.tsx`, replacing the placeholder.
- New `components/charts/BarChart.tsx` and `LineChart.tsx`: hand-written SVG with tap and hover tooltips and visually hidden tables.
- A 4 / 12 week segmented control.
- Rate cards with ▲/▼ against the previous period, using "—" when null.
- A per-source table, with the note "since <date>" when `since_scanlog` is set.

**Tests:**
- The range switch refetches.
- A null rate shows "—".
- Tables exist for both charts.
- Tooltips appear on focus and tap.
- The per-source table renders with the since-note.

Report the gzip delta and the total against +90 KB. Commit: `feat(overhaul): Analytics page`.

### Task 6: Deploy (controller)
- [ ] Build, restart, and check every tab on the phone viewport and at ≥900 px.
- [ ] Tell the owner.
