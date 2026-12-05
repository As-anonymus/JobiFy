# Naukri invites: what the probe saw

Passive probe on 2026-12-05 (`python -m jobapp.portals.naukri.invites_probe`), using the owner's Naukri profile. It opened `https://www.naukri.com/mnjuser/inbox` and never clicked. Scrubbed samples are in `tests/fixtures/naukri/invites/`.

## Endpoint

- `POST https://www.naukri.com/cloudgateway-nc-js/nc-services/v0/template/ni-inboxusermails-svc-tmpl_v0`
- Body: `{"pageSize":20,"pageNo":1,"mailType":"","isUnRead":false}`. The inbox page sends this request itself on load. Load the page and capture the response (the same `_capture_json` approach as search). Don't send our own request.
- Response `successResponse`:
  - Totals: `total`, `mailsTotal` (17), `totalPowerNvite` (11), `unread`, `unreadPowerNvite`.
  - `inbox[]`: one entry per invite, newest first.
- With 17 invites, everything arrived in one page of 20. Paging beyond the first page was **not observed**. Read page 1 only, which covers the newest 20.

## Invite fields (`inbox[]` item)

| What | Field |
|---|---|
| Kind of invite | `powerNvite` is 1 for a **Pro invite**, 0 for a regular NVite. `messageType` is always `recruiterMail`. `jobDetails.applyUrlData.type` is `NVITE` or `saje-broadcast`. |
| Job id | `jobDetails.applyUrlData.jobId`: 12 digits, e.g. `031226025057`, the same format as search `jobId`s but a **separate id space**: 0 of 17 invite ids matched a search id live. A search job is linked to an invite only by company+title. |
| Title | `jobDetails.jobTitle` |
| Company | `companyDetails.companyName` (empty for some consultancies; then try `jobDetails.miscJobDetails.clientName`, else "") |
| Location | `jobDetails.jobLocation` (comma-separated text, e.g. "Hyderabad, Bengaluru, Delhi / NCR") |
| CTC | `jobDetails.jobCtc.{minimum,maximum}` in lakhs. When `miscJobDetails.hidesalary` is true, the candidate is shown no salary, so it counts as **not disclosed** (ruling R5). `miscJobDetails.salary` holds text like "21.0 lacs - 30.0 lacs" when shown. |
| Experience | `jobDetails.jobExperience.{minimum,maximum}` |
| Questionnaire | `jobDetails.questionairreAttached` (sic) |
| Recruiter's message | `jobDetails.miscJobDetails.jobDesc`, as HTML. This is the full recruiter text: the same content as the single-mail endpoint's `mailBody.body`, checked on one invite. `titleText` / `dynamicContentLine` hold a one-line teaser. |
| Links | `<a href>` inside `jobDesc`, plus bare `https://` text, e.g. "Copy past the below text in Google… https://forms.gle/…" |
| Recruiter | `sender[0].{name,email}`, `vCardInfo.*`. Not stored by the app; scrubbed in fixtures. |
| Already applied | `isApplied` (bool), `appliedDate`. 13 of 17 were already applied. |
| Read / unread | `isRead` (all 17 were read). Don't use it for "new"; a new invite is one not stored and not applied. |
| Date | `dateTime`, ISO with +0530 |

There is also a single-mail endpoint, `GET …/resman-aggregator-services/v1/inbox/users/self/mail?vcardId=…&messageId=…&uniqueId=…`, which Naukri calls when an invite is opened. **The app doesn't need it**, because the list already carries the message.

## How the three kinds look (seen in the owner's 17 invites)

- **Google Form** (1 of 17): "Interested candidates please find the registration form: … https://forms.gle/…". The link is plain text in `jobDesc`.
- **Reply by email** (3 of 17):
  - "Kindly share cvs to <email>". The request and address are in one sentence; `classify()` gives `mail`.
  - "please share your updated profile with me at <email>, along with the details below: Total Experience: …". `mail`.
  - "share the following details along with your updated resume: Current Location: … Notice Period: … Best Regards, <name> <email>". The request is in one sentence and the address **only in the signature**. Today's `classify()` says `direct`, which is wrong for the owner's intent. Ruling R6 fixes it in Task 2b.
- **Direct / questions:** the rest. `questionairreAttached` is true on 9 of 17.

## Not observed

- Unread invites, and invites on a second page.
- A `docs.google.com/forms` link. Only `forms.gle` was seen.
- Whether invites expire, or how Naukri removes them.
