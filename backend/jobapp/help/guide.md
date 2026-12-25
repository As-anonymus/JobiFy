# Help guide

## How the app works
The app runs on your Mac and you control it from your phone. It looks for jobs, matches them to your search profiles, and puts the good ones in Review. Some jobs it applies to for you, some wait for your tap, and some need you to answer a question or finish the application yourself.

Everything happens inside its own Chrome windows on the Mac, signed in as you. If something is stuck, Home shows it under "Needs you". The five tabs along the bottom are Home, Review, Tracker, Analytics and Profile.

## Home
Home is your dashboard. At the top you see a greeting, whether the app is Running, Scanning or Paused, and when it last synced. Below that are "Needs you", Overview, Pipeline, Automation, Upcoming (interviews), Live activity and Recommended jobs.

The bell shows how many things need you and jumps to that list. Sections like Upcoming and Live activity can be collapsed. Home refreshes by itself, faster while a scan or apply is running.

## Needs you
This list on Home holds everything that is waiting for you. You may see a "Logged out" card for a portal where you need to sign in again on the Mac, an "Apify token" card when a job source has no working token, a "Needs answer" card with an Answer button when a site asked something, a "Needs you" card with the reason when something else stopped the job, and a "Failed" card with Retry or Open.

Tap "I've logged in again" once you have signed in on the Mac and the app carries on. When the list is empty it says "All caught up".

With Gmail connected and the local AI on, "Emails about your jobs" on Home shows emails that look like an interview, a test, a rejection or an offer for a job you applied to; tap to mark the job, or "Not right". When a recruiter writes to you about a role at a company you haven't applied to, a "Recruiter reached out" card shows the company, the role and who wrote. "Add to Tracker" adds it to the Tracker as Applied, so that company's next emails are matched to it; Dismiss hides it. The emails are read on this Mac only and the app never replies for you.

These cards each have a Skip button. To clear many at once, tap "Skip all failed" or "Skip all that need you" above the cards; the app asks first, then moves every such job (not only the ones shown) to Skipped. A job whose posting has expired or been taken down is skipped by itself with "Job closed".

## Pause and Resume
The Pause button at the top of Home stops everything at once. A scan that is running stops straight away, and nothing new is scanned or applied until you press Resume. Resume also clears a portal that was stopped after repeated errors, but not a login wall, which needs you to sign in.

Each source card also has its own Pause and Resume. Pausing one source leaves the others running. The global Pause always wins.

## Overview and Pipeline
Overview shows four numbers: total applications, new matches in the last 7 days, recruiter replies in the last 7 days, and interviews. Each has a small trend line and a change against the week before.

Pipeline shows how many applications are Applied, Interviewing, in Offer or Rejected. Tap a count once to see what it means, and tap it again to open the Tracker filtered to that group.

## Automation and source cards
The Automation strip shows today's numbers: scanned, matched, applied against the daily cap, mails sent, the next scan, and the last good scan. Under it, a carousel has one card per source: Naukri, Workday, LinkedIn, Company careers and LinkedIn posts.

Each card shows its health (Online, Paused, or a problem), the daily apply cap for sources that apply, how many jobs are queued, and the last and next scan. Naukri and Workday have a "Scan now" button. The Apify-based sources scan on their own schedule. When this computer loses its internet connection, sites show "No internet, waiting" and go on by themselves once it is back. A site with an error has a "Try again" button (here and in Profile).

While jobs are queued, the card says when the next apply can go out, or why it is waiting (outside active hours, daily cap reached, paused). A line like "Today: found 110 · new 2 · filtered 105 (few keywords 80, location 20)" shows what today's scans did and the top reasons jobs were filtered out.

"Queue all (N)" queues every job in Review that this source can apply itself. Jobs that apply on a company site are never queued. Queued jobs still go out within the daily cap, the gap between applies, active hours and Pause. When you switch Auto-apply on for a source, the jobs from that source already waiting in Review (found in the last 7 days, at or above the profile's minimum score) are queued too. Older ones stay in Review: use Queue all for them.

If a source finds 50 or more jobs over two days but matches none, its card shows a warning with the main reason, and you get one notification a day until it matches again. Check that search profile's keywords, locations and experience.

## Upcoming interviews
When you mark a job as Interview you can add a date, time and a note (a round, link or interviewer) on the job's details page and tap "Save interview". Home then lists it under Upcoming, soonest first, up to five. The time you enter is your local time. Once the time has passed, the interview drops off the list.

## Review
Review is where new matches wait for you. Search by title, company or skill, and use the filter button for source, found via, work mode, place, how recently posted, and minimum score. The tabs at the top are New, Needs you, Saved and Skipped.

Each card shows the company, location, match ring, salary, matched skills and tags. Tap a card to open its details. The three-dot button opens more actions such as Skip.

## Apply, Skip and Mark applied
On a Review card the paper-plane button queues the job to apply on the Mac. The three-dot menu has Skip, a link to the posting, and for company-site jobs "Mark applied" and Take over.

Skip moves the job to the Skipped tab and shows an Undo. Mark applied is for jobs you applied to yourself. After you tap Apply, the job is queued and a message tells you whether it will go now or wait for active hours, the daily cap or a resume after Pause.

## New, Needs you and Skipped
New holds matches that are ready to apply to. Needs you holds jobs that stopped and wait for you: the portal asked a question the app could not answer from your Answer bank, or something else went wrong, which the card explains. Skipped holds jobs you skipped, with a note of when.

In Needs you, tap "Answer questions" and answer one question per step. Your answers are saved to the Answer bank, and the job is queued again. A card without a question has "Apply again" instead. Home and the job's own page show the same reason and the same button. Restoring a skipped job puts it back where it came from.

## Review card warnings
Some LinkedIn cards carry a warning line. "Easy Apply not confirmed yet — may open the company site" means the app has not yet checked whether the job can be applied to inside LinkedIn. It may turn out to be a company-site job.

"Sent back: not Easy Apply — apply on the company site" means the app tried, found no Easy Apply, and returned the job to Review. You get a "Sent back to Review" notification when that happens. Apply on the company site yourself, or use Take over.

## Match score
Each job gets a score from 0 to 100 based on how many of your profile keywords appear in the title and description. The match ring on the card shows it. Jobs under your profile's minimum score are dropped and never reach Review.

Jobs are also filtered by your location, work mode, job type, experience, company type, block words, skipped companies and minimum pay. Job details has a "Why this matches" box with the matched keywords.

## Company ratings and tags
A card shows the employer's AmbitionBox rating after the company name: green from 4.0, amber from 3.0, red below. It comes from the rating Naukri shows with its jobs, so it fills in as scans run, and a LinkedIn job at the same company shows it too. Below the title sit company tags such as Fortune 500, Global 500, India 500, Big 4, Foreign MNC, Indian MNC, Corporate, Startup or Agency (a recruiting firm posting for a client). These come from a built-in list and may be out of date.

Tap the company name on a job's details to open its company page: the rating with a link to its reviews, its tags, and every job the app has there. Add your own tags, such as Dream or Avoid, or remove a wrong one. In Review, Filters has a Company group to show only some tags and "Hide ★ below" to hide low-rated companies; jobs with no rating stay.

## Job details
Tap a job to open its details. You see the match, the status and the actions that fit it, such as Apply, Skip, Mark applied, Answer questions, Retry or Open job. Below are the recruiter email, the resume section with "Tailor resume", the skills, and a Timeline of everything that happened to the job with dates and sources.

On a job that applied, "Set status" lets you move it to Interview, Rejected or Offer. "Ask about this job" opens the chat with the job attached.

## Tracker
The Tracker lists every job you have applied to, grouped as In progress, Applied, Interviewing, Offer and Rejected. Search by company or role, and use the chips All, Replied, Interview and Failed.

Jobs still in progress are split by where they stand. Applying now is the job the robot is filling in. Up next lists queued jobs in the order each site will apply them, with the time of the next one. On hold means the site is waiting, and the card says why: for example "Stopped after 3 failures in a row. Tap Resume on Home", outside active hours, or the daily limit. Trying again soon is a job that hit a temporary error and will be tried again by itself.

On a wide screen you can switch between Board and List. Swipe a card left, or press and hold it, to change its status. The Mail button at the top opens the recruiter mail tracker. Tap a card to see its timeline.

## Changing a status
Only you set Interview, Rejected and Offer. Swipe a Tracker card left, or press and hold, to open "Change status". From Applied you can pick Interview, Rejected or Offer. From Interview you can pick Offer or Rejected. From Offer or Rejected you can go "Back to applied".

A message confirms the move and offers Undo. Moving a job to Interview, Rejected or Offer also cancels any follow-up email that was still waiting.

## Statuses and chips
Chips on a card show where a job is. Queued and Applying mean it is waiting or being applied to now. Applied means it went through. Mail sent and Followed up are the recruiter emails. Viewed means the recruiter looked at your application. "Replied ✉" means a recruiter replied. "Replied?" means a possible reply.

Interview, Offer and Rejected are set by you. Failed means the apply did not finish. "Take over queued" and "Taking over" show a Take over in progress.

## Timeline events
Job details lists events in plain words: Applied, Mail sent, Followed up, "Email not sent", "Recruiter viewed", "Recruiter replied", "Possible reply", "Apply failed", Queued, "Queued again", "Answers sent", "Needs answers", "Recruiter invite", Restored, and "Back to Review". Status changes you make show as "Marked Interview" and so on.

Each line says where it came from, such as Naukri, LinkedIn, Workday or Gmail, and when.

## Naukri
Naukri is the main source. Every 15 to 25 minutes (inside active hours) the app searches Naukri for each of your profile's keywords, reads your recruiter invites, and sometimes reads Naukri's recommendations. It signs in using its own Chrome window, so you log in on the Mac once.

If your Naukri login expires, Home shows "Logged out". Log in on the Mac, then tap "I've logged in again". The app applies through Naukri's Apply button and answers its questions from your Answer bank.

## Naukri recommendations and Neo picks
The app reads Naukri's Recommended Jobs tabs at most once every two hours. Each job shows where it came from: Search, Based on applies, Handpicked, Profile match, Preferences match, "You might like", Recommended, or Neo picks.

Neo picks are read at most twice a day. When Neo has nothing new, the app presses its "Show missed jobs" button and reads those; it never presses "Apply to all" and never answers in Neo's chat. Jobs you approve are applied to on their own Naukri page. A job found twice keeps its first source. These jobs go through the same filters and score as search results. A failed recommendation read never stops your normal search.

## Naukri invites
Recruiters can invite you on Naukri. The app reads your invites on each scan and filters them only by your hard rules: block words, skipped companies, location and minimum pay. The keyword score and posting age do not apply.

Invites carry an "Invite" label. Some can be applied to directly, some link to a form, and some ask you to reply by email. Open form or send the details yourself, then tap "Mark applied". The app never fills a recruiter's form for you.

## Company-site jobs
Some jobs send you to the company's own careers page. Cards for these show "Apply on company site" and the Naukri to company site label. If that page is a Workday site, the app hands the job to its Workday applier instead.

For any other site, tap "Fill on company site": the app fills the form and you check and submit it. You can also just open the link. Afterwards tap "I submitted it" in Take over, or "Mark applied" on the job.

If the live view is too small to fill in a form, tap "Open in Chrome window" in Take over. The same page opens in a normal full-size Chrome window on the computer JobiFy runs on, and your resume is attached when the site asks for it. You can close JobiFy meanwhile. When you are finished, tap "Take over is open" on Home and then "I submitted it" (it becomes Applied) or Cancel (it goes back to Review). On a phone you can reach that window through screen sharing, or open the company page in the phone's own browser. The window closes after an hour without any change.

## Workday
Workday is the careers system many big companies use. The app watches a list of Workday company sites, applies through them, and creates the account on a company's site the first time you apply there. The account password is kept safe on the Mac.

Verification emails are read from your Gmail automatically, which needs Gmail connected. By default Workday jobs wait in Review for your tap rather than applying on their own. If a CAPTCHA appears, the job stops as Failed so you can finish it.

For "How did you hear about us?", the app picks a career site, an advert or a job board, in that order; when the choice opens a list of its own (Job Sites, then LinkedIn, Indeed and so on), it picks inside it the same way, else "Other". When Workday says a question is required only after Save and Continue, the app fills it from your saved answers, or asks you once in Needs you and remembers your answer for the next company.

## My work and education
Workday fills its My Experience page by reading your resume, and it often mixes up titles, companies, dates and degrees or leaves them empty. Under Profile, "My work and education" is where you enter your jobs and schools once. "Read them from my resume" fills in a first version for you to check; nothing is used until you tap Save.

When the app applies on a Workday site it matches each job and school there to one of yours, corrects what is wrong and fills what is empty. If it can't tell which of your jobs an entry is, it asks you. It does not add an entry Workday left out, or delete one. If Workday refuses a value, the app tries your saved one once more, then asks about that field only and shows Workday's own message.

## Workday companies
Under Profile, "Workday companies" lists the careers sites the app watches. Tap to add one by pasting its careers-site address, for example one ending in myworkdayjobs.com, and give it a name. You can delete a company too.

Companies are also added automatically when the app sees a real Workday link on a Naukri or LinkedIn job. The app never guesses addresses. Each company shows when it was last scanned.

Each company also shows its account. "Sign-in refused" means the company's Workday did not accept the saved password, and "Sign-up did not finish" means it may be wrong. Open the company's sign-in page, choose Forgot password, set a new one, and save it in the box here. Use the same email address JobiFy applies with. The password is kept only in the computer's own password store and is never shown again. After one refusal JobiFy does not try that company again until you save a new password; its jobs wait in Needs you. After saving, "Put jobs back in Review" returns the jobs that stopped at the sign-in. Nothing is sent until you tap Apply.

## Greenhouse
Greenhouse is another careers system many companies use. The app checks a list of company Greenhouse job boards every 6 hours using Greenhouse's free public job list, and any Naukri, LinkedIn or careers job whose Apply link is a Greenhouse page is handed to the Greenhouse robot.

The robot reads the job's questions first and answers them from your answer bank; anything it can't answer is asked of you before any form opens. It uploads your resume as it is and never writes a cover letter. If Greenhouse emails a security code, the code is read from your Gmail. If a CAPTCHA appears, the job stops as Failed so you can finish it. Greenhouse jobs wait in Review for your tap unless you set Greenhouse to Auto in a search profile.

## Greenhouse companies
Under Profile, "Greenhouse companies" lists the job boards the app checks. Tap "+ Add company" and paste any Greenhouse link for that company, or just its board name. Boards are also added automatically when a job links to one. You can switch a board off or delete it.

## LinkedIn Easy Apply
LinkedIn jobs found through the Apify source can be applied to inside LinkedIn with Easy Apply, using the app's own signed-in Chrome window. It keeps your contact details, picks your resume, answers questions from the Answer bank and submits.

If it hits a question it cannot answer, the job goes to Needs you. If it meets a CAPTCHA, a security check or a login page, it stops and Home shows LinkedIn as logged out. The app never tries to get around a check. Tap Sign in on Home to sign in again from your phone.

## LinkedIn link check
Many LinkedIn jobs have no Easy Apply and instead lead to the company's site. Once a day the app opens up to 20 of your matched LinkedIn jobs, one page at a time, and reads where the Apply button leads. It only runs inside LinkedIn's active hours and never at the same time as Easy Apply.

A Workday link puts that company on the Workday list and routes the job there. Other links become company-site jobs. A CAPTCHA or security check stops the check for the day.

## Apify job sources
Three sources run through Apify, a service with a free monthly credit: LinkedIn jobs, Company careers, and LinkedIn posts, where recruiters write that they are hiring. You paste your Apify token under Profile → Job sites → Apify.

The app keeps its spending under a monthly cap, 4.50 dollars by default and never above 5. When the cap is reached, these sources pause until next month. Jobs from them go through the same matching and show their own labels.

## Search profiles
A search profile says what you are looking for: keywords, block words, locations, skipped companies, work mode, job type, company type, experience range, how recently posted (default 3 days), minimum pay in LPA, and a minimum score.

Open Profile → Search profiles to add or edit one. You can have several. If a job matches more than one profile, it uses the best score. Archived profiles stop searching.

## Auto-apply
Each profile has an Auto-apply switch: apply without review when all answers exist. Below it you can override it per portal with a three-way choice. Workday starts as off, so Workday jobs wait for you.

With auto-apply on and every answer known, a job is queued straight away. If a question is unknown, the job goes to Needs you instead of being skipped. With it off, matches wait in Review for your tap. Switching it on later also queues that profile's jobs from the last 7 days still waiting in Review for that site; saving tells you how many.

## Answer bank
The Answer bank stores your answers to common application questions such as notice period, current and expected pay, experience and work authorization. Open it from Profile. Each entry has a label, an answer, aliases (other ways the question is worded), a kind and a Sensitive switch.

Sensitive answers stay hidden until you tap them. When a portal asks a new question, you answer it once on your phone and it is saved for next time. Edits only affect future applications.

"Common questions" at the top of the Answer bank covers six questions nearly every Workday form asks in its own words: the right to work, visa sponsorship, having worked for the company before, relatives there, a non-compete and being at least 18. Pick Yes or No once and the app gives that answer however the form words it. You can also tick "Use my answer whenever a form asks this" while answering one. "Ask me each time" turns it off again. Work rights are answered only when the job is clearly in your own country (a job that says only "2 Locations" is asked), and "worked here before" only when your work is saved under "My work and education" and the company isn't in it.

When a new question looks like one you have answered, the app offers "Same as ...?" with a button to use that answer. With the local AI installed it can also suggest a match in quite different words. It never fills a suggestion by itself, and without the AI, or when it is slow, you simply get the question.

## Pacing
Pacing is under Profile → Settings → Pacing, with a switch for Naukri, Workday and LinkedIn. You can set how often it scans (a random time between your minimum and maximum, not for LinkedIn), the gap between applications, the daily apply cap, and active hours. Two things skip the gap: a job you have just answered questions for applies straight away, and so does a Take over. The daily cap, active hours and Pause still apply to both.

Defaults are a 15 to 25 minute scan, 45 to 180 seconds between applications, 25 applications a day and 09:00 to 21:00. LinkedIn is slower on purpose: 10 a day with 5 to 15 minutes between each. The daily mail cap, 15 by default, is also here.

## Daily caps and active hours
Each portal has a daily apply cap and active hours. Outside active hours nothing scans or applies. Once the cap is reached, queued jobs wait for the next day and a message says so.

These limits keep activity looking like a person and protect your accounts. When three applies in a row fail for a portal-level reason, the app stops that portal and Home shows an error until you press Resume.

## Resume versions and tailoring
Job details has a "Tailor resume" button. The AI rewrites your resume for that job, never inventing experience, and you see a preview, a list of changed bullets and any warnings under "Check these". Choose "Save as version" or Discard. It usually takes 10 to 40 seconds.

To change your resume, open Profile → Resume and tap "Upload new resume", on your phone or your computer. The PDF is kept exactly as it is, as a new version, and JobiFy uses it from the next application. Companies see your file name with the version number, such as "My Resume_v2.pdf". Earlier versions stay: tap "Use this one" to go back to any of them. If an AI-written version is in use, tailoring still starts from your latest upload. Naukri and Instahyre use the resume on your profile there, so change it on those sites too.

Saved versions appear in the same list, with a default prompt you can edit. The version marked "In use" is sent unless you tailored one for that job. The tailored resume is used for Workday, LinkedIn, recruiter emails and company-site Take over.

## AI connection
Ask and resume tailoring use an AI provider, set under Profile → Email & AI. You can use Google Gemini (it has a free tier), OpenAI or xAI. Choose the provider, paste your key, tap "Load models", pick a model and tap Test.

Without a connection, tailoring says to connect one and Help can only search the guide. Disconnect removes the key. Only your question and the guide (and, for a job question, its status and history) go to the AI.

## Connections
The Profile screen has four cards. Job search: your search profiles, resume, answer bank, and your work and education. Job sites: each site's status (tap one for its hours and caps), Pacing, Workday and Greenhouse companies, and Apify. Email & AI: Gmail (it reads Workday verification emails and replies, and sends recruiter emails once reconnected with permission to send), recruiter emails and follow-ups, and the AI switch (Local on this Mac, or an online provider). App: your name, theme, notifications, help and the version. Settings with a form open when you tap Change.

If Gmail says "Read only — reconnect to send", tap Reconnect and approve sending.

## Recruiter emails
When a job posting contains a recruiter's address, the app can email them from your Gmail with your resume attached, after you apply. This is off until you turn on the Recruiter emails switch in Profile → Email & AI.

It also needs Gmail reconnected with permission to send. It uses your profile's email template and your first and last name from the Answer bank (nothing is sent until both are filled in), and only mails the first address in the posting. It never mails the same address twice in 30 days.

## Follow-up emails
If nobody replies, the app sends one follow-up after a number of days you choose under "Follow up after" (4 by default, from 1 to 14). It goes in the same email thread, without an attachment, using an editable follow-up template.

It is cancelled if the recruiter replies, or if you move the job to Interview, Rejected or Offer. Only one follow-up is ever sent.

## Email limits and timing
Recruiter mail only goes out on weekdays between 09:00 and 19:00 local time, and not while the app is paused. The daily mail cap is 15, counting first emails and follow-ups together. You can change it in Pacing.

Jobs you applied to before turning emails on are not mailed automatically. On a job's details page, "Send email" sends one for an applied job that has an address and no mail yet.

## Mail tracker
Open it with the Mail button on the Tracker. It sorts each email into Waiting, Followed up, Replied and Problems. Each card shows the company, the date, and a line such as the reply preview, with "Open in Gmail".

Problems covers emails not sent, bounced addresses, and "May have been sent — check Gmail". The app checks Gmail for replies every five to ten minutes. If emails are off, the screen says so.

## Take over
Take over lets you finish a stuck application from your phone. The Mac opens the job's page and streams it to you. You tap to click, drag to scroll and use the keyboard button to type.

Use it when a job is in Needs you or Failed on Naukri, Workday or LinkedIn, or for company-site jobs. Tap "Take over" on the job. Only one session runs at a time. Typed text is never saved or logged, and a session ends after 15 minutes without input.

## Take over on Naukri, LinkedIn and Workday
Start Take over from a job that needs an answer or failed. The stream starts as soon as the Mac is free. It stays on that portal's own website; if the page leaves it, the stream blanks and ignores your taps.

When finished, tap "I'm done". The Mac checks the page for a confirmation and marks the job. If no confirmation is seen it says so, so check the portal. Cancel leaves the job as it was.

## Filling a company form
Open a job marked "Quick form" or "Needs an account" and tap "Fill on company site". The company's page opens in a full-size Chrome window on the computer JobiFy runs on, with a small JobiFy bar in the corner. Go to the application form (sign up or sign in yourself if the site wants an account) and press "Fill this page". On a phone the same button is above the live view.

Empty boxes are filled from your Answer bank and your resume is attached unchanged. Green: a saved answer to that question. Yellow: a similar saved answer, or one whose unit may differ, so check it. Red: required, and no saved answer. "Save my answers" on the bar keeps what you typed in the yellow and red boxes for next time. On a form with several pages, press Next yourself and then "Fill this page" again.

The app never presses Next or Submit, never types passwords or codes, never ticks consent boxes, never changes what you typed, and never makes an answer up. Some sites use unusual boxes that stay empty. When you have submitted it, tap "I submitted it" in JobiFy.

## Closed jobs on company sites
Once an hour JobiFy reads the public page of some waiting company-site jobs, each one about every three days. A job whose page says it is closed, or whose page is missing on two checks a day apart, moves to Skipped as "Closed by the employer". Pages that can't be read, LinkedIn and Indeed links are left alone. If you put such a job back, it is not closed again.

## Missing answers
Profile › Answer bank shows the questions that have no saved answer: those that stopped an application, those a company form asked, and common ones. Answer each once and it is used from then on. "Not needed" hides a question.

## Filtered-out jobs in Analytics
Analytics lists jobs from the last 14 days that match your skills but that a setting in your search profile hid, each counted once, with the reason. "What you could change" says how many more jobs one change would have let in; its button makes that change in your search profile, for every site. Where Auto-apply is on, the new matches are applied to by themselves. City suggestions are Indian cities and Remote only.

## Take over on company sites
For "Apply on company site" jobs, Take over opens the company page in a separate Chrome window, so accounts you create stay signed in. The app fills boxes only when you press "Fill this page" (see "Filling a company form"). You press Next and Submit yourself.

When the site asks for a file, your resume is attached automatically, the tailored one if you made it. If the page moves to another website, you see "This page left the company site" and an Allow button. When you are done, tap "I submitted it" and confirm. The job becomes Applied. Cancel puts it back in Review.

## CAPTCHA and verification
The app never solves a CAPTCHA, one-time code or security check, and never hides that it is automated. When one appears the apply stops and the job shows Failed with a note that a verification needs you.

Open the job and use Take over to complete the check yourself. A portal-wide challenge pauses that portal and shows "Logged out" on Home until you sign in again on the Mac.

## Hidden Chrome windows
The app uses its own Chrome windows, one per portal, kept separate from your normal Chrome. They open as background tabs so they do not steal your screen, and they hide themselves a moment after launch. They keep working while hidden.

To sign in (or again, after a site logs you out), tap Sign in on Home or under Profile → Job sites: the site's login page opens in the app's window and shows on your phone, like Take over. Type your details and any code there; it closes by itself once you're in, and waiting jobs carry on. Works for Naukri, LinkedIn and Instahyre. The windows are never shared between Naukri, LinkedIn, Workday and company sites.

## Sign in from your phone: when a check won't work
At the Mac itself, tap **Use the real Chrome window** on the sign-in page: the app's Chrome window for that site comes to the front with the login page, and every check works as usual. Sign in there; the sign-in page in the app updates by itself.

Some checks don't work in the live view, such as "Press and hold" or a slider puzzle, because the live view sends only taps and typing. For those, tap **Open Mac screen** on the sign-in page. Your phone opens the Mac's real screen in a screen-sharing app, where you can press, hold and drag like at the Mac itself. Finish signing in in the Chrome window there; the sign-in closes by itself once you're in, and waiting jobs carry on. Come back to the app and tap Retry to see the result.

One-time setup:
1. On the Mac: System Settings → General → Sharing → turn on **Screen Sharing**. Under its (i) button, allow your Mac user.
2. On the phone: install a free VNC app, for example **RealVNC Viewer** (iPhone or Android).
3. Keep Tailscale on, on both. The button opens the Mac by the same name you use for this app, and the VNC app asks for the Mac's user name and password.

On a Windows PC, install a VNC server instead (for example TightVNC) and allow it through the firewall for Tailscale only.

The screen is reachable only through your own Tailscale network. The app never solves the check for you: you do it on the screen.

## Notifications
Turn on phone notifications under Profile → Settings with the Enable button; Send test checks it works. On iPhone, add the app to your Home Screen first and open it from there.

You are notified when jobs need answers, a portal needs a login, applications are sent, a job is sent back to Review, and recruiters reply. Several of the same kind within ten minutes are combined. Nothing is sent before 09:00 or after 21:00.

## Analytics
Analytics shows how the search is going over the last 4 or 12 weeks: applications per week, recruiter replies per week, and reply rate, interview conversion and offer rate with changes against the previous period.

A "By source" table shows found, matched, applied, replies and interviews for each source. It is empty until there is something to count.

## Why didn't my job apply?
Open the job and look at its status and Timeline. Common reasons: you have not tapped Apply and auto-apply is off; the job is queued and waiting for active hours, the daily cap, the gap between applications, or Resume after a Pause; the portal is logged out or stopped after errors; or a question needs an answer.

Failed jobs show the reason on the card. Retry, or open the job and use Take over.

## Why am I not asked questions?
The app only asks when a portal needs an answer your Answer bank does not have. If every question matches a saved answer, the job applies without asking. Questions are matched by wording and aliases, so a similar question is answered automatically.

If you expected a question, check the Answer bank for an existing entry. A needed answer that is blank counts as unknown and will be asked.

## Why is it still in Review?
A job stays in Review until you act or auto-apply sends it. Reasons it is still there: auto-apply is off for that profile or portal (Workday starts off); it needs an answer (see Needs you); it is a company-site job that you must apply to yourself; it came from a recruiter invite that wants a form or an email; or it was sent back from LinkedIn.

Tap the card to see what it needs.

## Why did a job disappear?
A job leaves Review when you skip it, mark it applied, or apply to it. Skipped jobs sit in the Skipped tab and can be restored. Applied jobs move to the Tracker.

A job is never shown twice: the same job found by several searches or sources, and the same company and role on different portals, count as one. Jobs below your minimum score or matching a block word never reach Review.

## What the app never does
The app never sends your answers, resume or emails anywhere except the portal you are applying to and, for resume tailoring and Ask, your AI provider. It never solves CAPTCHAs, never disguises its browser, and never changes your Naukri profile or resume.

It never fills recruiter forms or company-site forms for you. Everything stays on your Mac, and the phone connects only to you, never to anyone else.

## Using Help and Ask
Ask is the round chat bubble in the bottom-right corner of every screen (except Take over). Drag it anywhere by hand; it snaps to the nearer side and stays where you put it. Tap it, type a question or tap a suggested one, and press Enter or the arrow for a short answer based on this guide, with links to the sections it used. The conversation stays while the app is open; close it with × or Escape. The book icon in the chat, or Profile → Help & questions, opens the Help guide, where you can search all sections and tap one to open it.

Ask never takes actions for you. On a job's page, or opened from "Ask about this job", it can also look at that job's status and history, but never your answers, resume or emails. The job shows as a chip above the box; tap × to ask without it. Without an AI connection, Ask suggests matching help sections instead.

## Backups

Profile › App › Backups. JobiFy saves its database and your resumes once a day and keeps the newest 14. "Back up now" makes one at once. "Restore" goes back to an earlier day: today's data is saved first, applications already sent are kept so nothing is sent twice, and the app stays paused until you tap Resume. You can also copy each backup to a second folder, such as a USB drive. Passwords are not in a backup.

## The installed app: PIN, setup and Gmail

If you installed JobiFy from the download page, you sign in with a PIN instead of Google.

- **Setup** (Profile › App › Setup) lists what is left: resume, job search, answers, job sites and Gmail.
- **Change PIN** is under Profile › App. Other devices then need the new PIN. After 5 wrong tries JobiFy makes you wait, longer each time.
- **Forgot the PIN**: quit JobiFy, delete `account.json` in its data folder (Mac: `~/Library/Application Support/JobiFy`, Windows: `%LOCALAPPDATA%\JobiFy`) and open JobiFy again. Your jobs, answers and resumes stay.
- **Gmail** connects with an app password: turn on 2-Step Verification in your Google account, create an app password at myaccount.google.com/apppasswords and paste its 16 letters. Some work accounts don't offer app passwords.
- **Quit JobiFy** is in the icon's menu and under Profile › App. Closing the browser tab doesn't stop it.
- **The icon** in the Mac's menu bar, or by the clock on Windows (it may be behind the small arrow), shows that JobiFy is running. Its menu has Open, Pause, Start when I sign in, Update and Quit.
- **Update**: choose Update in the icon's menu, or Profile › App › App updates. JobiFy backs up your data, installs the new version and starts again; if the new version doesn't start, the previous one comes back.
