# Today status, Queue all, and the scan funnel

Owner asked (2026-12-12) to build the three top suggestions after two confusions this week: "why only 9 Naukri
applies today?" and Workday silently matching nothing for a week.

## Goals
- Each source card on Home answers "what is it doing and why": applied today / cap (exists), queued + wait
  reason (exists), **next apply time**, **jobs waiting in Review that the app could apply**, and **today's
  funnel** (found, already seen, filtered out with top reasons, new).
- **Queue all**: one button per apply portal queues every Review job that portal can apply itself (the same
  rule the single Apply button uses). Daily cap, gaps, active hours and Pause still apply.
- **Stuck alert**: a source that found >= 50 jobs over the last 48 h of scans but matched none shows a warning
  on its card and sends one push notification per 24 h.

## Non-goals
- No change to matching rules, caps or pacing. No auto-queue on switching Auto (the button covers it).
- Company-site jobs are never queued.

## Approaches
1. Extend `/api/home` portal rows + one POST endpoint (chosen: Home already polls it; no new screen).
2. A separate Today screen: more navigation, duplicates the source cards.
3. Retro-queue automatically when a portal is switched to Auto: surprising, and the owner can't see what it did.

## Design
- Matching: `reject_reason(posting, profile, now, check_score=True) -> str | None` returns one of
  blocked, too_old, work_mode, job_type, company_type, location, experience, salary, keywords; `evaluate`
  uses it. `select_new_matches` counts the lowest-id profile's reason into `stats["filtered_by"]`; a Workday
  job failing its keyword check after the detail page counts as keywords.
- Home portal row gains `next_apply_at`, `ready_to_queue`, `funnel` {seen, duplicate, filtered, new,
  filtered_by} summed over today's scan logs, and `stuck` (warning text or null).
- `POST /api/portals/{portal}/queue-ready` -> `{queued: n}`; events source "owner", priority false.
- Stuck push: checked after each scan; `PortalState.stuck_notified_at` holds the last push.
- Frontend: SourceCard shows the new lines, a "Queue all (N)" pill, and the warning.
