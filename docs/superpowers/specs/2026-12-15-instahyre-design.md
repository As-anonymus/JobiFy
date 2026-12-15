# Instahyre (short design) — approved by owner 2026-12-15

**Intent.** Owner's Instahyre profile is set up; Instahyre's own "matching" feed is the source they trust.
Apply from the app like Naukri.

**Checked live (look-only, every write blocked):** the app's Chrome passes Cloudflare on Instahyre once signed
in. The matching feed is JSON (`/api/v1/candidate_opportunities/candidate_matching?…&limit=10&offset=N`,
`meta.next`, `meta.total_count`). A job's **Apply** (in its "View job" panel) sends one request:
`POST …/candidate_matching/apply {"job_id", "is_interested": true, …}` — no form.

**Design.**
- Portal `instahyre` (browser robot, app's own Chrome profile, sign-in helper `jobapp.portals.instahyre.login`).
- Discovery: open the matching page, read the feed pages through the page (GETs the site itself makes),
  every page until `meta.next` is empty (cap 15 pages). Each job → JobPosting (title, company, locations,
  Instahyre keywords as skills). Then the normal matcher/profile filters.
- Apply: open the matching page, open that job's view, click **Apply**; Applied only when the apply response
  is 2xx. Any challenge/sign-in page → needs login / Take over. Never retried after the click.
- Pacing: 15/day, 3–8 min gaps, 09:00–21:00. Auto-apply off until the owner turns it on (like Greenhouse).

**Approaches considered.** Apify (no actor reads the signed-in matching feed); calling the apply API
directly (rejected: the robot clicks like the owner would, so CSRF/session stay Instahyre's own).
