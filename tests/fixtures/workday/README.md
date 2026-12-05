# Workday discovery fixtures

Captured 2026-12-05 by `python -m jobapp.portals.workday.probe https://db.wd3.myworkdayjobs.com/en-US/DBWebSite --q "data scientist"` (Deutsche Bank, tenant `db`, host `db.wd3.myworkdayjobs.com`, site `DBWebSite`). Public job data only. Signed-out session, no cookies or tokens in these files. Each file is the probe's wrapper: `{url, status, method, request_post_data, body}`.

## jobs_search.json: `POST /wday/cxs/db/DBWebSite/jobs`, status 200

- Request body sent by the page: `{"appliedFacets":{},"limit":20,"offset":0,"searchText":"data+scientist"}`. Note the page sends `+` for spaces.
- `body.total`: 7. `body.userAuthenticated`: false.
- `body.jobPostings[]`: `title`, `externalPath` (`/job/<location-slug>/<jobPostingId>`), `locationsText`, `postedOn` ("Posted 30 Days Ago", "Posted 30+ Days Ago"), `bulletFields` (`["R0390098"]`: the requisition id is the first entry).
  - Some postings may have no `locationsText` or `postedOn`. Treat them as optional.
- `body.facets[]`: `facetParameter`, `descriptor` and `values[]` (`descriptor`, `id`, `count`). The facets are `jobFamilyGroup`, `Country` (India id `c4f78be1a8f14da0ab49ce1162348a5e`), `Location` (e.g. "Pune - Business Bay") and `workerSubType`.
  - Location matching uses `locationsText`. The facets are not used for filtering in Plan 3.

## job_detail.json: `GET /wday/cxs/db/DBWebSite/job/<location-slug>/<jobPostingId>`, status 200

- `body.jobPostingInfo` holds:
  - `id`, `title`, `jobDescription` (HTML), `location`, `postedOn`, `startDate` (YYYY-MM-DD), `timeType` ("Full time")
  - `jobReqId` ("R0390098"), `jobPostingId`, `jobPostingSiteId` ("DBWebsite", case differs from the URL), `country.descriptor`
  - `canApply`, `posted`, `includeResumeParsing` (true: "Autofill with Resume" available), `jobRequisitionLocation`, `externalUrl`, `questionnaireId`
- Other keys: `body.hiringOrganization`, `body.similarJobs`, `body.userAuthenticated`.

## Not observed

- No HTTP 429 or block page on this single, page-driven load.
- The search page also loads `approot`, `userprofile`, `sidebar` and `videoplayerlabels` JSON under `/wday/cxs/`. These aren't saved here, and the jobs capture should match on the `/jobs` path only.
