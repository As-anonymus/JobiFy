# Naukri recommended jobs — design (short)

Approved by the owner 2026-12-10.

## Why
The app only finds Naukri jobs through the owner's 10 keyword searches. Recently that has produced about one new match per scan. The goal is more jobs to apply to. Naukri's own Recommended Jobs page (`/mnjuser/recommendedjobs`) lists far more. A read-only look on 2026-12-10 found 228 unique jobs across its five tabs, and the app had seen only 4 of them. 39 of those passed the owner's current filters.

## Goals
- Read all five Recommended Jobs tabs: Applies, Handpicked for you, Profile, Preferences, You might like.
- Feed them through exactly the same pipeline as search results:
  - dedupe, filters and keyword matching (`matching.evaluate`)
  - review / auto-apply, the daily cap and the Naukri apply flow
  - Workday hand-off and phone questions
- Show on each job where it came from: Search, Applies, Handpicked, Profile, Preferences or You might like. Owner call: Review and Tracker show it as a small label.

## Non-goals
- Naukri Neo, Workday web search and the remote "take over" view are separate, later work.
- No change to filters. The "posted within 3 days" setting stays as the owner has it (the owner was offered 7 days for recommendations and kept 3).

## Anti-goals
- Building or replaying Naukri's internal API requests ourselves. The app opens the page and clicks the tabs like a person, then reads the responses the page itself makes. This is the same "capture what the page loads" method keyword search uses (`NaukriAdapter._capture_json`).
- Never clicking Apply, Save or anything other than the five tab headers on that page.
- A recommendation failure must not stop or fail the keyword search for that scan.

## Observed facts (2026-12-10 probe, scrubbed notes only)
- Page: `https://www.naukri.com/mnjuser/recommendedjobs`. Tabs are `.tab-list-item` elements with text "<Name> (<count>)". The first tab ("Applies") is active on load.
- Each tab triggers `POST https://www.naukri.com/jobapi/v2/search/recom-jobs`. The body contains `"clusterId"`:
  - Applies: `null` on first load, cluster id `apply`
  - Handpicked for you: `RecoCID_recommended`
  - Profile: `profile`
  - Preferences: `preference`
  - You might like: `similar_jobs`
- The response has the same shape as search: `jobDetails[]` items with jobId, title, companyName, jdURL, placeholders, tagsAndSkills, createdDate and so on. `parse_search_response` parsed all of them with 0 skipped. The response also carries `recommendedClusters[]` (clusterId, clusterName, jobCount).
- Counts that day: 27 / 74 / 74 / 75 / 73.

## Decisions
- Cadence: read the recommendations at most once every 2 hours, inside the Naukri active hours (09:00–21:00), as part of a normal Naukri scan after the keyword searches. Owner call: recommendations don't change every 15 minutes, and this keeps the visible window time short.
- A job found by both search and a tab keeps its first source. The label shows the first source.
- Health: a failed recommendations read is logged and noted in the scan stats (`reco_failed`), and the portal stays healthy. A Naukri login or challenge page is treated as it is today: stop, never work around it.
- Fixtures: scrubbed copies of one recom-jobs response, with job data kept and nothing about the owner. No probe output with personal data is committed.

## Left to the builder
- Where the 2-hour "last read" time is stored (portal_state is fine).
- The exact name of the source column or field, and its migration.
- The label styling, following the existing chips.
