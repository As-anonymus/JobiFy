# Visual overhaul ("Phase 1.5"): design

**Status.** On 2026-12-10 the owner pasted a "Premium AI Job Automation SaaS" brief, followed by "apply it" intent. They then approved this reading of it with a "yes":
- the bottom tabs stay on the phone, and a sidebar appears on wide screens;
- real data only;
- the brief's overlapping pages are merged;
- the build order is Apify sources, then this, then Phase 2.

## Intent
The app works, but it looks basic and static. The owner wants a first look to say "an AI career assistant is working for me continuously": premium, dark-first, alive, and trustworthy. The brief mentions commercialising the app. That needs multi-user accounts and raises portal-terms questions, so it is **not** part of this work. This work is the look and the experience only.

## Goals
1. **A dark-first design system.** The brief's palette as tokens:
   - background `#090B14`, sidebar `#101421`, card `#171C2B`, elevated `#1D2435`;
   - accent `#748BFF`, violet `#A78BFA`, success `#34D399`, warning `#FBBF24`;
   - text `#F4F5FA`, muted `#929BB0`.

   A light theme remains. A Theme setting (Dark / Light / System, default **Dark**) lives in Profile › Settings and is stored in `localStorage`. The Inter font is self-hosted (bundled woff2; no font CDN, so the PWA works offline and makes no third-party calls). One icon set for the whole app: `lucide-react`.
2. **Navigation.**
   - On the phone, a 5-item bottom tab bar: Home, Review, Tracker, Analytics, Profile.
   - At 900px and wider, a collapsible sidebar with the same 5 items plus badges. Its collapsed or open state is remembered. A compact owner block sits at the bottom (the profile name, and the automation status dot).
   - Merges from the brief: Discover Jobs = Review; Applications = Tracker (list view); Settings = a section of Profile.
3. **Home**, from top to bottom:
   - **Header.**
     - A greeting by local time of day with the owner's first name, taken from the first profile's name. The subtitle is the brief's line, "Your next career opportunity is closer than you think."
     - An automation status pill: Running with a pulsing dot, Scanning with an animated ring, or Paused.
     - Pause / Resume, and "Last synced <relative time>".
     - A bell with a count, which scrolls to Needs you. Real push notifications come in Phase 2.
   - **Needs you,** as it is now, restyled.
   - **Four metric cards:**
     - Total applications (all time);
     - New matches (7 days);
     - Recruiter replies (7 days);
     - Interviews: the count of applications in `interview`, until Phase 2 adds dates.

     Each card has an icon, a large number, a change against the previous 7 days (▲/▼ with %), and a 14-day sparkline.
   - **Pipeline:** an animated segmented bar for Applied, Interviewing, Offer and Rejected, with counts and percentages. Tapping a segment selects it and shows a tooltip; tapping again opens the Tracker filtered to it.
   - **Automation Control Center.**
     - An overview strip: status, jobs scanned today, matched today, applied today, next scan, last successful scan.
     - One card per source: Naukri, Workday, LinkedIn, Company careers, LinkedIn posts. Each card shows the source's mark (letter monogram + colour; no third-party logos), connection health, scanning state, today's applications against the daily cap as an animated bar (apply portals only), the last scan, a countdown to the next scan, **Scan now**, and a **per-source Pause/Resume**.
   - **Live activity feed:** the last 30 events with icon, text, relative time and status colour. New items slide in. It polls every 30 s, using the same poll as Home.
   - **Recommended jobs:** the top 3 ready matches by score, each with the company monogram, title, company, location, salary, experience, match ring (%), up to 3 matched skills and job type, plus Apply and View details. Apply follows the existing `applyKind` rules.
4. **Review.** It keeps today's structure: segments, search, filters, the ⋯ menu, Undo. Cards are restyled with a match ring, matched skills, salary and experience. Job details gains a **"Why this matches"** block: score, matched keywords, which profile matched, and a short sentence built from those.
5. **Tracker.**
   - On the phone, the grouped list as it is now, restyled.
   - At 900px and wider, a **Kanban board** with Applied, Interviewing, Offer and Rejected columns, plus a slim In progress column when it isn't empty.
   - Drag and drop moves a card. It is allowed only along the existing `NEXT` transitions: disallowed columns are dimmed while dragging. Each move shows a toast with Undo, the same as a swipe.
   - A List/Board toggle, remembered.
6. **Analytics** (new page, real data). Ranges 4 weeks and 12 weeks.
   - Applications per week (bar chart).
   - Reply rate: replied ÷ applied.
   - Interview conversion: (interview + offer) ÷ applied.
   - Offer rate.
   - Per-source performance table: found, matched, applied, replies, interviews, by `portal_label` / `found_label`.
   - Recruiter replies per week (line).
   - This period against the previous one (▲/▼).

   Charts are hand-written SVG components with no chart library. They have tooltips on hover and tap, and accessible tables behind them (`<table>`, visually hidden).
7. **Profile.** Sections restyled. A new **Settings** group holds Theme, Pacing, Connections and Workday companies. Profile is still where personal info, resume, skills/keywords, preferences, locations, salary (`min_ctc_lpa`) and automation preferences (auto-apply) live, as they do today.
8. **An "alive" layer everywhere.**
   - Skeleton loaders replace "Loading…".
   - Polished empty states (icon + one line + action) and error states (message + Retry).
   - Button press scale, card hover lift on pointer devices, animated progress bars, a page fade/slide of 150–200 ms, tooltips, and dropdown/sheet transitions.
   - All motion uses CSS transitions and keyframes and respects `prefers-reduced-motion`.

## Non-goals and anti-goals
- **No mock or sample data** in the shipped app. A metric with no data shows "—" or an empty state, never a made-up number.
- No multi-user accounts, sign-up, billing or marketing pages.
- No behaviour regressions. Every existing action, rule and test keeps working; tests are ported where the markup changes.
- No glow overload, no gradient everywhere, no generic admin table look. Gradients only on the primary action, the active nav indicator, progress fills and the match ring.
- No third-party runtime calls: fonts, icons and charts are all bundled.

## Constraints
- **Contrast:** WCAG AA, at least 4.5:1 for text, in both themes. Extend the existing contrast test to the new tokens.
- **Bundle:** at most +90 KB gzip over the current build. Measure it and put the number in the final report.
- **Touch targets:** at least 44 px on the phone.
- **Accessibility:** charts have a table equivalent, and drag and drop has the ⋯ menu as its non-drag alternative (it exists).
- **Backend additions** are read-only aggregates, plus one per-source pause flag. All are owner-only.

## Approaches considered
1. **Restyle in place on the existing component set (chosen).** New tokens and a few new components (MetricCard, Sparkline, PipelineBar, SourceCard, ActivityFeed, MatchRing, Skeleton, EmptyState, Sidebar, KanbanBoard, charts). It keeps the tested behaviour and touches the visuals and new sections. The cost is that some Phase 1 markup is reworked.
2. Adopt a UI kit (shadcn/Radix/Tailwind). The look comes faster, but it means a styling-system migration across every screen, a larger bundle and risk to the 244 tests. Not worth it for one owner.
3. Rewrite the frontend. Rejected: it throws away the tested behaviour, which the brief forbids.

## Backend additions
- **`GET /api/home`** adds:
  - `metrics: {total_applied, matches_7d, replies_7d, interviews, prev: {matches_7d, replies_7d, applied_7d}}`;
  - `series: {applied, matches, replies}`, each a list of 14 daily counts, oldest first, in local days;
  - `today: {scanned, matched, applied}`;
  - `last_synced_at`.
- **`GET /api/activity?limit=30`:** newest first. It merges `ApplicationEvent`s (queued, applied, failed, needs_answer, mail_sent, viewed, replied, status changes) with scan completions. Each item is `{id, at, kind, text, app_id?, portal?}`. Scan completions need a small new `ScanLog(portal, at, stats JSON)` table, written at the end of each `run_scan` and pruned to 30 days.
- **`GET /api/analytics?weeks=4|12`:** weekly buckets and per-source rows, as in goal 6.
- **Per-source pause:** `PortalState.paused: bool`, plus `POST /api/portals/{portal}/pause` and `POST /api/portals/{portal}/resume`. `run_scan` and the apply queue skip a paused source. The global pause stays as it is.

## Left to the builder
- Exact spacing, sizing and animation curves within the tokens.
- The component file layout (follow the existing `components/` and `screens/` pattern).
- Which Lucide icons to use.
- The Kanban drag implementation (HTML5 drag events at ≥900px are enough; touch drag is not needed, since the phone uses the list).

## Builder-check answers (2026-12-10, controller's calls)

1. **Build against the Apify sources' finished state.** The Apify sources plan (`docs/superpowers/plans/2026-12-10-apify-job-sources.md`) lands first. It adds:
   - `SOURCE_PORTALS`;
   - the sources in `/api/home`'s worker portals;
   - scan-now support for them.

   The cards cover `PORTALS + SOURCE_PORTALS`. Only `PORTALS` show the daily apply-cap bar. `PortalState.paused` and its routes apply to all five.
2. **Scan counts come from `ScanLog`.** `ScanLog.stats` stores `run_scan`'s stats dict as is: `seen`, `new`, `duplicate`, `filtered` and any extras.
   - Home's "scanned today" is the sum of `seen`; "matched today" is the sum of `new`.
   - Analytics "found" is the sum of `seen` per portal.
   - Before the first `ScanLog` row these show "—", with the note "since <first log date>". Nothing is back-filled.
3. **Interviews.**
   - The big number is the current count in `interview`.
   - The sparkline and the change come from events: `ApplicationEvent(kind="status_set", detail="interview")` per local day, and those counts over 7 days against the previous 7 days.
   - Total applications shows its all-time number. Its change line reads "+N this week" (applied in the last 7 days against the previous 7), with that label, so it can't be misread.
4. **Analytics rates use the applied-in-range cohort.**
   - Reply rate is applications applied in the range that have a `replied` event at any time, ÷ applications applied in the range. Interview and offer rates work the same way, with `status_set` interview/offer.
   - "Previous period" is the preceding window of equal length.
   - Per-source table: found/matched come from `ScanLog` and from `Application.created_at` in the range; applied, replies and interviews come from the cohort.
5. **Routes.** Analytics lives at `/analytics`. Profile keeps its sub-routes: `/profile/pacing`, `/profile/workday` and the rest. "Settings" is a group on ProfileHub that links to them, plus the Theme control inline. "Connections" is the existing `ConnectionsCard` on ProfileHub. Existing tests are ported, not rewritten.
6. **Owner name.** A new field, `AppSettings.owner_name` (string, default ""), editable in Profile › Settings. When it is empty, the greeting falls back to the first word of the first profile's name. If that's also empty, the greeting has no name. The sidebar owner block shows the same name, plus the automation status.
7. **Activity items.** The server builds `text` ("Applied to <title> at <company>", "Naukri scan: 12 new matches", and so on). Each item carries `app_id` for application events and `portal` (`apply_portal(job)`, or the `ScanLog` portal). The server limits the list to the newest 30 after merging. The wording per kind is the builder's call.
8. **Bundle budget.** The +90 KB gzip limit covers JS and CSS only. Fonts are separate: Inter variable, latin subset only, woff2 at most 50 KB. Import Lucide icons individually (named imports, tree-shaken).
