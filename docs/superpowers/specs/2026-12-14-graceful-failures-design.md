# Graceful failures: sort every failure, and a fairer stop

Owner request (2026-12-14): "the errors are not gracefully handled, it breaks too often".
Last 7 days: 58 applied, 49 failures on 18 jobs. About 27 of them were not real failures. They were
temporary problems, questions only the owner can answer, or jobs that don't belong on that site.
Separately, one job failing 3 times (Synoptek) stopped all of Naukri.

## Goals
- A card says **Failed** only when the robot really broke, or after the app has already retried.
- A temporary problem is retried quietly, a few minutes later.
- Something only the owner can do goes to **Needs answer**, with the reason in one plain line.
- The stop catches a broken robot, not one bad job, a network drop or a slow site.

## Non-goals
- No new robots and no self-repair step for page widgets: that's item 3, later.
- No retry of anything that may already have been submitted. Duplicates are worse than a red card.

## 1. Four kinds of failure
One function, `failure_kind(reason) -> "temporary" | "needs_you" | "not_applicable" | "broken"`,
reads the adapter's raw reason (before it is shortened for the card).

| Kind | Examples (live reasons) | What the queue does |
|---|---|---|
| temporary | internet disconnected / `ERR_…`, `Page.goto` timeout, "Apply took longer than", "No apply response", browser closed | Back to **queued**, not before `retry_at` (10 min, then 30 min). After 2 automatic retries it becomes **Failed**: "Tried 3 times: …". Never counts toward the stop. |
| needs_you | "`<company>` needs: …" (Workday required fields), "Workday sign-in failed", file upload required | **Needs answer** with no questions and the plain reason. The card already offers **Apply again** and Take over. Doesn't count toward the stop. |
| not_applicable | "Not Easy Apply" with no company link | **Skipped** with the plain reason (still in Review → Skipped). |
| broken | anything else (click blocked, an option that can't be chosen, "Unexpected error") | **Failed**, as today. |

**Safety:** a reason that says the application may already be out ("Submitted but no confirmation
seen", LinkedIn's "Submitted — no confirmation seen") is never temporary, whatever else it says. It
stays Failed, so a submitted application is never sent twice. Naukri's "No apply response" is safe to
retry: the robot already detects a job that's applied and records it as Applied.

**New fields** on `applications`: `auto_retries` (int, default 0) and `retry_at` (UTC, nullable). The
migration helper adds them on start. A manual Retry or Apply again resets both. The queue picks the
next job only from those with no `retry_at` or one in the past.

## 2. A fairer stop
- Counts only failures that point at the site or the robot (today's rule), and never temporary ones.
- Counts **different jobs**: the same job failing again doesn't add to the count.
- Still 3 in a row. An applied job, or a question for the owner, resets it (as today).

## Approaches considered
- **Classify in the queue from the reason text (chosen):** one place, every robot benefits, and it's
  tested against the reasons seen live. Cost: a new adapter message needs a pattern to be sorted.
- Each robot returns a kind: more precise, but touches 5 robots and every one of their tests. Can
  follow later for the messages that matter.
- Retry everything once: simplest, but risks duplicates after a submit, and hides real breakage.

## Tests
- `failure_kind` covers each kind with the live reasons above, and the submitted markers stay out of
  temporary.
- Queue: a temporary failure is requeued with `retry_at`, is skipped until then, fails for good after
  2 retries, and leaves the stop count alone. needs_you becomes Needs answer and not_applicable becomes
  Skipped. The same job failing 3 times doesn't stop the site, while 3 different jobs do.
- A manual Retry clears `retry_at` and `auto_retries`.
