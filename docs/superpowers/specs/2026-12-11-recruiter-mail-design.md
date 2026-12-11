# Recruiter mail + Mail tracker — design (short)

**Date:** 2026-12-11 · **Status:** approved by the owner in chat ("ok"), 2026-12-11.

## Intent
When a job posting carries a recruiter's address, email the recruiter from the owner's Gmail with the resume attached. Send one follow-up 4 days later if nobody replied. Show every mail's state in a Mail tracker: **Waiting → Followed up → Replied**. This implements §7.5 of `2026-12-04-job-app-design.md`, with one change the owner made: **one automatic follow-up is now allowed**. That replaces the earlier "no follow-ups".

## Decisions
**Owner's decisions**
- The follow-up is sent automatically, one per mail, after 4 days with no reply.
- It is cancelled when the recruiter replies, or when the application becomes Interview, Rejected or Offer.

**From the original spec**
- No LLM writes any mail. Mail uses templates only.
- Daily mail cap is 15, with first mails and follow-ups counted together.
- Never email the same address twice within 30 days, and never email about the same company and role twice.
- The sender name is the answer bank's First name plus Last name. If either is blank, nothing is sent.
- The resume is `resume_for(job)`: the job's saved tailored version, else the default, else the original. It is attached byte-for-byte.
- Mail follows the apply toggle. It is queued when the application is applied, or when it is handed off as "Apply on company site".

**My calls (the owner can veto)**
- **Master switch:** "Recruiter emails" is off by default. Nothing sends until the owner turns it on after checking the templates.
- **Gmail permission:** Gmail must be reconnected once to grant `gmail.send`. Until then the Connections card says "Read only — reconnect to send", and mail waits.
- **Recipients:** only the first address found in the posting is emailed.
- **Follow-up form:** it goes in the same Gmail thread (Re: subject, In-Reply-To), has no attachment, and uses an editable global template.
- **Sending window:** mail goes out only on weekdays (Mon–Fri), 09:00–19:00 local time, and not while the app is paused. Replies are checked every 5–10 minutes (randomized).
- **No backfill:** jobs applied before the switch is turned on are not mailed automatically. Job details gets a "Send email" button for any applied or handed-off job with an address and no mail yet. The same button covers Naukri "reply by email" invites.
- **Deferred:** "Replied (probable)", meaning mail from the company's domain in a different thread, is left for later. Only replies in the thread count.
- **Reply notification:** a recruiter's reply sends the push of kind `reply`, which already exists.

## Out of scope
- Probable replies.
- Reading the Naukri inbox.
- Multiple follow-ups.
- Mail to more than one address per job.
