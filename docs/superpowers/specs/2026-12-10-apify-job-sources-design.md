# More job sources through Apify (free tier): design

Status: approved by the owner in conversation on 2026-12-10. The owner said "integrate these also as job source" about the two Apify actors, and "integrate a free source" when choosing the budget.

## Intent

The owner wants more jobs to apply to. Today the app finds jobs only on Naukri (search, invites, recommendations) and through Workday links reached from Naukri. LinkedIn has many more listings. It also has recruiter "We're hiring, send your CV to …" posts, which never appear in LinkedIn's Jobs section. Companies' own careers sites are a third pool.

## Goals
- Add three sources, each read through Apify's HTTP API with the owner's own Apify token:
  1. **LinkedIn jobs**, from actor `johnvc/linkedin-jobs-api`. It reads public listings with no login.
  2. **Company careers**, from actor `pk07007/ats-jobs-api`. It reads a daily index of careers sites (Workday, Greenhouse, Lever, Keka, greytHR, Zoho Recruit and others) and returns direct company apply links.
  3. **LinkedIn hiring posts**, from a no-login LinkedIn post-search actor. Choose it at build time (see "Left to the builder").
- Jobs from these sources follow the existing pipeline: profile matching, dedupe, Review, Tracker. Each shows its own source label.
- Workday jobs from any of these sources are applied by the existing Workday adapter with all of its existing rules: answer bank, R17 consent, one resume, pacing, caps and hours.
- **Stay inside Apify's free $5/month credit.** The app enforces a monthly cap. Default $4.50, editable.

## Non-goals and anti-goals
- **Never touch the owner's LinkedIn account.** No LinkedIn login, cookies, Easy Apply automation or messaging. Easy Apply jobs and "DM me" posts are manual: open on LinkedIn.
- **No paid Apify plan.** Never exceed the cap. When the cap is reached, the sources stop until the next month.
- **No automatic emails to recruiters.** A post that says "send CV to x@y" gets a mail button that opens the owner's mail app with a prefilled subject and body (a `mailto:` link, as invite replies work today). The owner attaches the resume and sends it. The Gmail scope stays read-only and Workday-only.
- **No stealth on our side, and no scraping by the app itself.** The app only calls api.apify.com. Never scrape Google, directly or through a "Google search" actor.
- **No mock data.**

## Constraints
- The token is stored in Keychain as `apify_token`, read with `config.get_secret`, and sent as an `Authorization: Bearer` header, never in a URL. It is never logged, returned, shown or committed.
- Owner-only API; the server stays on 127.0.0.1. Leave TLS verification on.
- Pause and active hours apply to scanning these sources, as for every portal.
- Personal values (keywords, locations) come from the profile at run time. None go in code, fixtures or docs.
- Fixtures are recorded responses with real names, emails and URLs scrubbed. Leak-grep before committing.

## Approaches considered
1. **Apify actors through the HTTP API (chosen by the owner).** Cheap, no login, structured JSON. The cost is a third-party dependency. The LinkedIn actors read public LinkedIn pages, which LinkedIn's terms don't allow. The owner was told this and chose it. The app's own exposure is a vendor API call.
2. Official job APIs (Adzuna, Jooble), Greenhouse/Lever public APIs per company, and LinkedIn job-alert emails through Gmail. These are proposed, and the owner hasn't decided. They stay on the list for later; this design doesn't build them.
3. Apify's paid tier with post searches every 6 hours. The owner declined it ("free source").

## Design

### Portals
Three new portal names: `linkedin`, `careers` and `linkedin_posts`. Each has its own `PortalState` (health, next run, error) and adapter. Each adapter implements `discover(profile)` and `fetch_details(posting)`. Its `fetch_details` returns the description already in the result, with no second network call. None of them implements `apply`.

Labels:
- `portal_label`: "LinkedIn", "Company careers", "LinkedIn post". It becomes "LinkedIn → Workday" or "Company careers → Workday" when the job's `external_kind` is workday.
- `found_via_label` gets matching keys.

### Calling Apify
- Run endpoint: `POST https://api.apify.com/v2/acts/<user>~<actor>/run-sync-get-dataset-items`, with a JSON input and a request timeout of 300 s or less.
- Usage endpoint: `GET https://api.apify.com/v2/users/me/limits`, read before every run, for the month's usage in USD.
- **Budget rule:** skip a run when `usage + this run's worst-case cost > cap`. Worst case is max items × the actor's per-item price, kept in config next to the actor id. Record the skip in the portal state as "Monthly Apify budget reached", which is not an error.
- **Error handling:**
  - 401/403: health becomes `needs_token`, with the message "Apify token missing or invalid". No retries.
  - 402, or a usage/credit error: the source pauses until the 1st of next month, with a message.
  - Other errors: the existing portal error path and backoff.

### Inputs (from the profile)
- **LinkedIn jobs.** Inputs:
  - `keyword`: one call per profile keyword group, as the Naukri search does.
  - `location`: per profile location.
  - `timeRange`: past-24h when `posted_within_days` ≤ 1, else past-week. Drop locally anything older than `posted_within_days`.
  - `maxJobs`: 50.

  Every 6 h.
- **Company careers.** Inputs:
  - `keywords`: the profile keywords, comma-joined.
  - `countries: ["India"]`, plus `city` from the profile locations.
  - `postedWithinDays`: the profile value.
  - `includeDescription: true`.
  - `maxItems`: 40.

  Once a day. The index refreshes nightly.
- **LinkedIn posts.** Search terms are the profile keywords plus "hiring", sorted newest first, past day, 20 posts. Once a day.

At these sizes, one profile costs about $0.10 (jobs) + $1.20 (careers) + $0.90–2.40 (posts) a month, under the $4.50 cap.

### Mapping to jobs
- **LinkedIn jobs and company careers.** These become `JobPosting`s with:
  - `portal_job_id`: the source's job id.
  - title, company, location, `posted_at`, salary text and description, when present.
  - `url`: the posting page.
  - `external_url`: the `applyUrl` when present.

  `external_kind` then routes Workday jobs to the Workday apply queue (`apply_portal`). Other company sites are manual (Company site + Mark applied). A LinkedIn job with no external apply link, or one marked as a LinkedIn apply, is manual: "Open on LinkedIn".
- **LinkedIn posts.** Keep only hiring posts. Rule-based:
  - A post must contain a hiring signal: hiring, opening, vacancy, "looking for" with a role, "send your CV/resume", "apply".
  - A post with a job-seeker signal is dropped: "open to work", #opentowork, "I am looking for", "seeking opportunities".

  For each kept post, extract:
  - **Role:** a title-like phrase near the hiring signal, or else the first line, truncated.
  - **Company:** the author's company if the actor gives it.
  - **Emails and links.**

  Map the post to the existing invite model, so the existing Review and InviteActions UI handles it:
  - **mail:** the post has an email address. `reply_to` = that email.
  - **form:** the post has a non-Workday link.
  - **direct:** the post has a Workday link. That link is `external_url`, and Workday auto-apply may handle it.
  - Otherwise (DM or comment only): **form**, with the post URL as the link, so the owner opens the post.
- **Dedupe.** The existing company+title key and Workday-URL matching apply across portals, so a job already found on Naukri doesn't come back.

### Owner-facing UI
- Source chips appear automatically through `found_label` and `portal_label`.
- **Profile › Connections** gets an "Apify" row:
  - connected or not;
  - "$x.xx of $4.50 used this month";
  - the cap, editable;
  - per source, the last run and next run, with Scan now.
- Setup: the owner creates a free Apify account and pastes the token. The app stores it in Keychain. Paste-once, as the existing Workday password flow does.
- Home's Needs you shows a source in `needs_token` the way it shows a portal that needs a login.

## Left to the builder
- **Choosing the post-search actor.** Use the cheapest no-login actor that returns full post text, post URL and date. Candidates are HarvestAPI `harvestapi/linkedin-post-search` (about $1.50/1k) and `aolmo/linkedin-post-search` (empty searches free, 30 per search). Decide with one 10-post live test once the token exists. Until then, build against a recorded fixture.
- **Exact enum values** (`timeRange` and the others): verify against each actor's OpenAPI spec or a recorded run.
- **Scheduling:** whether the three sources hang off the existing `ScanScheduler` per portal or share one Apify runner. Follow the existing pattern.

## Builder-check answers (2026-12-10, controller's calls)
1. **Number of calls and budget.**
   - One Apify call per (source, profile) per run, rotating round-robin through the profile's keywords and locations. The rotation position is stored in the portal state. Each run uses one keyword and one location; for careers, all locations go into `city`.
   - Each source has its own monthly sub-budget, inside the overall cap: LinkedIn jobs $0.50, company careers $2.00, LinkedIn posts $2.00. A run is skipped when it would exceed its source's sub-budget, or when Apify's monthly usage plus the run's worst-case cost would exceed the overall cap.
   - The app keeps its own monthly spend per source, as items × per-item price.
   - Per-item prices are config values (the published "from" prices). The live check confirms or corrects them.
2. **No browser-era throttles for these sources.** Their adapters set `details_inline = True`. `run_scan` then skips `MAX_DETAILS_PER_SCAN` and the detail and profile sleeps, so every match in a paid result is stored.
3. **Fixtures.** Hand-write them from each actor's published output schema, with a header line saying they are unverified, and build against them. A final plan task, the live check with the owner's token, records one real response per actor, scrubs it, replaces the hand-written fixture, and fixes any field names that differ. No task waits on the token.
4. **Posts use normal scoring, not the invite hard-rules path.** They carry an `InviteInfo` with `source="linkedin_post"`, only so the existing Review and InviteActions buttons work. `select_new_matches` sends `linkedin_post` through the normal path: keyword score on title plus post text, `min_score`, block words, skip companies, location, and the post's age against `posted_within_days`.
5. **Workday companies.** Yes: upsert `WorkdayCompany` for Workday links from these portals too, with `source` set to the portal name, so the Workday adapter can find the tenant.
6. **Cadence.**
   - Intervals are fixed in code: LinkedIn jobs every 6 h, careers every 24 h, posts every 24 h. They are not on the Pacing screen.
   - These portals go in a separate `SOURCE_PORTALS` list, not `models.PORTALS`, so they get no apply caps or pacing fields.
   - Pause applies to them, as do the active hours. A run that falls due outside active hours runs at the start of the next window.
