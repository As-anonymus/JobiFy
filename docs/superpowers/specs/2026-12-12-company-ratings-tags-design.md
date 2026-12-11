# Company ratings and tags — design (short)

**Intent.** The owner wants to judge a job by its company at a glance: an employee rating and a
"what kind of company" identifier (Fortune 500, MNC, startup, agency…) on the job card itself.

**Approved (2026-12-12, owner: "yes build it").**
- Rating: the AmbitionBox rating + review count Naukri already sends with each job
  (`ambitionBoxData.AggregateRating / ReviewsCount / Url`). No extra requests, no other site scraped.
  Stored per company, so a LinkedIn job at the same company shows it too.
- Auto tags: a bundled, curated list (`backend/jobapp/data/company_tags.json`) matched by company
  name. Tags: `Fortune 500` (US list), `Global 500` (Fortune Global 500), `India 500` (Fortune India
  500), `Big 4`, and a type in Naukri's own words: `Foreign MNC`, `Indian MNC`, `Corporate`, `Startup`,
  plus `Agency` (a recruiting/staffing firm posting for a client). The list is curated by Claude, not
  an official feed; the owner corrects it per company.
- Own tags: on a company page the owner adds tags (e.g. Dream, Avoid) and hides any auto tag.
- Card: rating after the company name (green ≥ 4.0, amber 3.0–3.9, red < 3.0), company tags as
  their own chip row (max 3), shown only when present.
- Company page `/company/:key`: rating with a link to the AmbitionBox reviews, tags with add/remove,
  every job the app has at that company. Reached from the company name on the job page.
- Review filter: company tag (any of) and "Hide ★ below 3.0 / 3.5 / 4.0" (unrated jobs stay).

**Approaches considered.** (1) Built-in lists — picked: free, offline, no wrong guesses, misses
unknown companies. (2) AI guesses the type from the name — labels everyone, costs calls, can be
wrong. (3) Owner tags only — always right, all manual. Picked 1 + 3.

**Non-goals.** Fetching reviews from AmbitionBox/Glassdoor; auto-skipping jobs by rating or tag.

**Builder's calls.** Company key: list id when the name matches a list entry (exact, or the entry's
alias followed by more words — "Accenture in India" → accenture), else the name lower-cased with
punctuation and legal suffixes (pvt, ltd, limited, inc, llp…) removed. A rating is accepted only if
0 < r ≤ 5 and the URL is on ambitionbox.com (tracking query dropped). Tags: 1–24 chars, ≤ 8 own tags.
