# Naukri invites: short design

Approved by the owner on 2026-12-05. This extends `2026-12-04-job-app-design.md`. A small change.

## Intent

Recruiters invite the owner on Naukri through NVites and Pro invites. These signal real interest, but today the app only sees jobs that its keyword searches happen to find. The app should check for new invites on its own and act on them, so that no recruiter who picked the owner is missed.

## Goals

- Each Naukri scan also reads the owner's invites (NVites and Pro invites).
- New invites are filtered by the profile's **hard rules only**: block words, skip companies, locations, and minimum CTC (where "Not disclosed" passes). The keyword score and the "posted within N days" rule are **skipped** (owner chose B).
- Invites carry an **"Invite"** label on cards and in the Tracker.
- Three kinds:
  1. **Questions or direct apply.** These go through the existing Naukri apply flow: the answer bank, Needs-answer, and the profile's auto-apply switch.
  2. **Google Form link.** The invite goes to Review as **"Invite – fill form"**, with the link opening on the phone. The owner fills the form and taps **Mark applied**.
  3. **"Send these details by email".** The invite goes to Review as **"Invite – reply by email"**, showing the recruiter's message and address. Until the mailer exists, the owner replies personally and taps **Mark applied**. Once the mailer exists, the card gets **Send details**:
     - The app finds the list of requested items in the message, rule-based, after "share/send/mention/following details", across bullets, numbered lines and comma lists.
     - It matches each item to the answer bank with the same matcher used for screening questions.
     - It asks the owner once for unknown items and saves the answers.
     - It builds a "Item: answer" reply with the resume attached, which the owner reviews and sends from the phone.
     - Requests written in prose that it can't parse show the message for the owner to answer.
- Duplicates: a job seen as both an invite and a search result is one application. Once applied, it is never applied again.

## Non-goals and anti-goals

- **No auto-filling of Google Forms.** Every form differs, and a wrong submission can't be undone.
- **No AI** for reading or writing invite replies, for now. The owner may revisit this if too many invites fall back to "write it yourself".
- The Naukri profile and resume are never changed.
- Recruiter replies are never sent without the owner's review.

## Constraints

Everything in the main design applies:
- No stealth and no header spoofing
- Pacing, the daily cap and active hours
- On a login wall, stop and report
- Scrubbed fixtures

Invites are read from the owner's logged-in Naukri session in the app's Naukri Chrome profile.

## Approach

One sensible way. Add an invites read to `NaukriAdapter.discover` (or a sibling call made in the same scan) that returns `JobPosting`s marked as invites, plus the invite's kind and any form link or requested-details text.
- Matching uses a hard-rules-only path for invites.
- Apply reuses `NaukriAdapter.apply`.
- Other approaches don't fit:
  - A separate scheduler for invites would duplicate pacing and locks.
  - Treating invites as plain search results would apply the keyword score the owner chose to skip.

## Left to the builder

- **Data source.** First, a one-time passive look at the invites page in the app's Naukri profile, which never clicks, to learn the endpoint and fields and how the three kinds differ. Save scrubbed fixtures. The build follows what's observed there.
- The storage shape for invite kind, form link and request text.
- UI placement of the label and the two Review states, following `theme.css`.
- The "Send details" button is built with the mailer (design phase 4). Until then, only Mark applied.
