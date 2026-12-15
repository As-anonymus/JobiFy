# Indeed via Apify (short design)

**Intent.** Owner wants Indeed jobs in the app, applied in one place. Indeed has two kinds: "Apply with Indeed"
(on Indeed) and "Apply on company site".

**Approaches considered.**
1. Indeed robot in the app's own browser (Chrome, then Edge, signed in). Tried 2026-12-15: Cloudflare's
   "Verify you are human" loops even after the owner ticks it. Rejected; no stealth tools (owner asked for
   undetected-chromedriver; refused — evasion of bot protection is out of bounds for this app).
2. Browser extension in the owner's own browser (Indeed's personalised feed + answer-bank autofill, owner clicks
   Submit). Offered; owner declined for now.
3. **Chosen: Apify** (`valig~indeed-jobs-scraper`, $0.0001/job, country=in). No browser of the owner's touches Indeed.

**Design.**
- New Apify source `indeed` (SOURCE_PORTALS): one keyword × one location per run, rotating; datePosted from the
  profile's posted-within days (1/3/7/14); 50 jobs a run, every 8 h, $0.50/month sub-budget.
- `jobUrl` is the apply link. Workday / Greenhouse links hand off to those robots (existing routing); any other
  company site, and indeed.com links ("Apply with Indeed"), stay with the owner: card shows "Open on Indeed" /
  "Company site", Mark applied, Skip. No Take over for Indeed (Cloudflare).
- Matching, ratings (Indeed's employer rating), skip list and Review apply as for every source.

**Left out.** Indeed's personalised "Jobs for you" (needs sign-in); auto-apply on Indeed.
