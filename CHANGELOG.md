# Changelog

All notable changes to JobiFy are listed here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/): while the version starts with `0.`, a minor release
(`0.x.0`) adds features and a patch release (`0.x.y`) only fixes things.

## [Unreleased]

## [1.28.4] - 2026-12-30

### Fixed
- JobiFy's own Chrome windows no longer stay open with a blank page: a site's Chrome is closed after 5 minutes without
  work, and opened again for its next scan or application.
- Mac: those windows stay hidden while a scan or application runs; opening a job's page used to bring them back. A window
  you use for Take over or signing in stays in view until you are done.

## [1.28.3] - 2026-12-29

### Fixed
- A Chrome that stayed open after a scan got stuck (for example because the computer went to sleep) no longer blocks that
  site's scans until a restart: JobiFy closes it and goes on. Windows you opened yourself are never closed.
- Mac app: JobiFy's own Chrome windows hide again after they open.
- Workday: when a company's list says "No matches found", the list shown under it is no longer taken for results. A field of
  study such as "Computer Science and Engineering" is then looked up as "Computer Science", else what was there stays.

## [1.28.2] - 2026-12-29

### Fixed
- Workday: a School or Field of Study that Workday already filled no longer stops the application ("Could not search the options"). The old value is cleared before yours is searched; when the company's list lacks yours, a close value stays and a different one is asked.
- Workday: the school name saved in Profile counts as right even when another company needed a different name for it.

## [1.28.1] - 2026-12-25

### Fixed
- Resume check: a LinkedIn or GitHub link behind a word such as "LinkedIn", or behind an icon, is read from the PDF, so it
  is no longer suggested as missing and the AI keeps the address when it edits the resume.

## [1.28.0] - 2026-12-25

### Added
- Profile → Resume: "Upload new resume", from a phone or a computer. The PDF is kept exactly as it is as a new version and
  is used from the next application; "Use this one" goes back to any earlier version.

### Changed
- Tailoring starts from the uploaded resume in use, and Profile and job pages show that resume, not always the first one.
- Deleting the version in use goes back to the latest uploaded resume, not to version 1.

## [1.27.2] - 2026-12-24

### Fixed
- Home counts a job you marked as applied under its own site, so the sites add up to "sent today". The daily limits still
  count only what the app sent.

## [1.27.1] - 2026-12-24

### Fixed
- "How did you hear about us?" on Workday: a long list of sources (Salesforce) is read to its end, and a common site such
  as Indeed or Glassdoor is chosen when it has no career site, job board, LinkedIn, Naukri or "Other".
- Home's "sent today" includes the jobs you marked as applied yourself, each job once. The daily caps still count only
  what the app sent.

## [1.27.0] - 2026-12-23

### Added
- **Common questions** (Answer bank): the right to work, visa sponsorship, having worked for the company before,
  relatives there, a non-compete and being over 18 are recognised in any wording on Workday forms. Confirm each answer
  once, there or while answering a question. Work rights are answered only for jobs clearly in your own country, and
  "worked here before" only after checking your saved work; anything unclear is asked as before.
- When no saved answer looks like a new question, the AI on this computer may suggest one ("Same as ...?"). It only
  suggests, looks twice, and never fills. Without it, or when it takes over 10 seconds, the question is simply asked.

## [1.26.0] - 2026-12-23

### Added
- **My work and education** (Profile): your jobs and schools, entered once or read from your resume for you to check.
  On a Workday site the app matches each entry of My Experience to one of them, corrects what Workday read wrongly
  and fills what it left empty. An entry it can't match for certain is asked, never guessed.

### Changed
- "Needs answer" now means there is a question to answer. Anything else that stopped a job says **"Needs you"** with
  the reason, and Home, Review and the job's page show the same reason and the same button.

### Fixed
- A value Workday refuses no longer ends the application: your saved value is tried once more, then only that field
  is asked, with Workday's own message.
- A required question that Workday shows only after another answer is now answered or asked, instead of stopping the
  application with "needs: ...".
- Signing in from `localhost:8000` works: it moves to `127.0.0.1:8000`, where Google comes back to.
- The app's own progress lines (what Neo returned, a job waiting for a retry, the internet coming back) now reach the
  daily log. Only warnings and errors did before.

## [1.25.1] - 2026-12-23

### Fixed
- **Neo picks never arrived**: the app read the first reply of Naukri Neo's page (its settings) instead of the one with
  the jobs. It now reads the job list, and the log says each time what Neo returned.

### Changed
- When Neo has nothing new, the app presses its "Show missed jobs" button and reads those jobs. It still never presses
  "Apply to all" and never answers in Neo's chat.

## [1.25.0] - 2026-12-22

### Added
- **A password box for each Workday company** under Profile › Workday companies, for when you reset a password or already
  had an account. It is kept only in your computer's password store. **Put jobs back in Review** returns the jobs that
  stopped at that sign-in; nothing is sent by itself.

### Fixed
- A password a company refused was tried again for every new job. Now it is tried once, you are told once, and the
  company waits until you save a new one.
- A sign-up that did not finish is shown, instead of its password being taken as good.

## [1.24.1] - 2026-12-22

### Fixed
- A job listed as "Chennai, Work From Home" counts as remote when Remote is in your locations, and Analytics suggests
  Remote for it. When two changes would bring in the same number of jobs, Remote is listed first.

## [1.24.0] - 2026-12-22

### Added
- **Fill on company site**: the company's page opens in a full-size Chrome window with a small JobiFy bar. Press
  **Fill this page** and the empty boxes are filled from your saved answers and your resume is attached. Green boxes are
  sure, yellow ones need a look, red ones need you. JobiFy never presses Next or Submit, never types passwords, never
  ticks consent boxes and never makes an answer up. **Save my answers** keeps what you typed for next time.
- **Analytics: matched your skills, but filtered out.** Which jobs your settings hid in the last 14 days, each counted
  once, why, and what one change would bring in, with a button to make it.
- **Missing answers** in the Answer bank: questions that stopped applications or that company forms asked, in one list.
- **Closed jobs leave Review by themselves**: JobiFy looks at waiting jobs' public pages on company sites, and moves the
  closed ones to Skipped.
- **Easiest** in Review's sort, and a label on each job: App can apply, Quick form, Needs an account, By hand.

### Fixed
- A job whose location says only "Work From Home" counts as remote when Remote is in your locations.

## [1.23.0] - 2026-12-22

The installed app (installer branches only).

### Added
- **An icon** in the Mac's menu bar and by the clock on Windows: shows that JobiFy is running, paused or needs an
  answer, with Open, Pause, Start when I sign in, Update and Quit.
- **One-click updates**: JobiFy downloads the new version, checks it, backs up your data, installs it and starts
  again. If the new version doesn't start, the previous one comes back.
- **Start when I sign in**, also on the Mac.

### Fixed
- Opening JobiFy on a Mac while it is already running now shows its page.

## [1.22.0] - 2026-12-22

The installed app (installer branches only).

### Added
- **JobiFy.dmg and JobiFy-Setup.exe**: install and open JobiFy like any other app, on Mac and Windows.
- **PIN sign-in**: no Google Cloud setup. Wrong tries make it wait, longer each time.
- **Setup page**: resume upload, job search, answers, job sites and Gmail in one checklist.
- **Gmail with an app password**: codes, replies and recruiter emails without Google Cloud.
- **Quit JobiFy** and **Change PIN** under Profile › App.

## [1.21.0] - 2026-12-22

### Added
- **Open in Chrome window** in Take over, for every job: the page moves to a normal full-size Chrome window on the
  computer JobiFy runs on, with everything already filled in. Your resume is still attached when the site asks for it. It stays open
  while JobiFy is closed; come back and tap **I submitted it**, or **Cancel** to put the job back.
- On a phone: open that window through screen sharing, or open the company's page in the phone's own browser and tap
  **I submitted it** afterwards.
- **Continue Take over** on Home and on the job leads back to one that is still open.
- **Greenhouse education**: School, Degree, Discipline and dates are filled from your saved answers, matched to
  Greenhouse's own lists. Anything not on its lists is asked once, before the form opens.
- **Greenhouse survey consent** is asked once per company, and ticked only if you said Yes.
- **Workday skills**: a required "Type to Add Skills" list is filled from your saved skills, only with names the
  company's list has. The first time, JobiFy asks you for them.

### Fixed
- A counting number on Home could flash a negative value.

## [1.20.0] - 2026-12-22

### Changed
- **Logs no longer pile up**: the app writes one file a day, `data/logs/server-<date>.log`, with the date and time on
  every line. Files older than 14 days are deleted, and there is a size limit. On a Mac the local AI's logs
  follow the same rule (on Windows, Ollama looks after its own).

## [1.19.0] - 2026-12-22

### Added
- **Daily backup** of the database and your resumes, on Mac and Windows: Profile › App › **Backups** shows the last
  one and warns when one fails. The newest 14 are kept. **Back up now** makes one at once.
- **Restore** goes back to an earlier day. Today's data is saved first, applications already sent since then are
  kept so nothing is sent twice, and JobiFy stays paused until you tap Resume.
- Optional **second folder** for a copy of each backup (a USB drive, iCloud Drive or OneDrive). Off until you
  choose one. Passwords and keys are never in a backup.

## [1.18.0] - 2026-12-22

### Added
- **Try again** on any job site with an error, on Home and in Profile, Workday and Greenhouse included: it clears
  the error, reads companies held after a lost connection again, and scans now.

### Fixed
- When this computer loses its internet connection, job sites show **No internet, waiting** instead of an error and
  go on by themselves seconds after it is back. Paid sources keep their schedule.
- A lost connection no longer puts Workday companies or Greenhouse boards on hold (30 minutes to 6 hours), and
  never counts towards stopping a site after failures in a row.
- **I've logged in again** shows in Profile only when a site has really signed you out.

## [1.17.0] - 2026-12-21

### Added
- **Resume** tab: an estimate of how applicant tracking systems read your resume, out of 100, worked out by fixed
  rules (no AI): readable text, contact details, standard headings, dates on roles, results with numbers, length
  and a parser-safe layout, each with a fix. **Against a job** (one of your jobs or a pasted description) adds
  keyword coverage (60% keywords, 40% format) and lists the job's skills missing from your resume.
- **What we read from your resume**: name, contact lines, sections and items, skills, size and the raw text.
- **Get AI suggestions**: up to 8 specific improvements; **Ask AI to do this** sends one to the chat.
- **Edit with AI**: ask for changes in a chat; each change shows the new score, what changed, and a warning for
  anything that is in neither your resume nor what you told it. Undo and Reset. **Export** downloads the PDF;
  **Update** (after a confirm) saves it as a new version and makes it the default the robots upload. The uploaded
  original (v1) is never changed.

## [1.16.1] - 2026-12-21

### Fixed
- A screening questionnaire the local model called an interview ("we have a few questions, you're invited to our
  screening process") is now kept as a **test to do** instead of being set aside.
- Emails that start with plain words and carry HTML further down (a recruiting tool's invite) are read as words:
  tags anywhere in the email are removed and entities such as `&nbsp;` are decoded.
- With two applications at the same company, an email goes to the role it names ("Thanks for your application -
  Technical Lead(AI Engineer)"), not just the most recent one.

## [1.16.0] - 2026-12-21

### Added
- A recruiter's email passed on by Naukri ("Your application for <role> at <company>", from
  name@messages.naukri.com) shows under **Messages from recruiters** on Home and on the job's page, with
  its form link ("Form to fill") and an **Open email** button. It is matched to the Naukri application by
  company and role ("Sr. ML Engineer" finds "Senior Machine Learning Engineer"), without the local model.
  Such mail from the last 3 days that was set aside before is picked up once. Read only: nothing is sent.

### Fixed
- The inbox sorter read HTML-only emails (all of Naukri's) as raw HTML, so the local model saw table markup
  instead of the email's words. It now reads the words.


## [1.15.1] - 2026-12-20

### Changed
- Save for later is on every job in Review (New, Needs answer and the job's page), not only the ones detected as
  company-site jobs: a LinkedIn job can turn out to apply on the company's site. A saved job can be marked applied
  from Saved even if it was skipped.

## [1.15.0] - 2026-12-20

### Added
- Local AI setup from the app: Profile › Email & AI › Local shows what's missing. With Ollama running, **Download
  models** has Ollama fetch the two models JobiFy uses (about 3.6 GB) with a progress bar, and picks the writing
  model when it arrives. Without Ollama it shows the one install step for this computer.
- `scripts/setup-local-ai.sh` (and `scripts\windows\setup-local-ai.ps1` on Windows): installs Ollama if it is
  missing, after asking, then downloads the models. The install-agent scripts offer it once at the end.

## [1.14.0] - 2026-12-20

### Added
- Save for later: a bookmark on company-site jobs (on the Review card, in its menu and on the job's page) keeps the
  job in a new **Saved** list in Review, newest first, with its company-site link, until you mark it applied or
  unsave it. Saving changes nothing else about the job.

## [1.13.0] - 2026-12-20

### Fixed
- App updates on a fresh clone: a branch that follows nothing on GitHub (a new local branch, or one Claude started)
  no longer reads as "updated directly". Check now links it to its GitHub branch (the same name, else `main` on a
  Mac and `windows-support` on Windows) and updates work from then on. A copy on a single commit, or one where Git
  can't be found, says so with the one command to run.
- On Windows the updater finds Git and Node.js in their usual install folders when the startup task's PATH lacks them.
- The app names the computer it runs on: "this PC" on Windows instead of "this Mac" (local AI, sign-in messages,
  Take over, toasts).
- Local AI says what to do when Ollama isn't running, and when it runs with no writing model downloaded yet (it
  used to show nothing).

## [1.12.0] - 2026-12-20

### Added
- Instahyre's Inbox in the app: after an Instahyre scan (at most every 30 minutes) the robot reads the Inbox the
  way its page does (GETs only; it never replies) and keeps each recruiter message with its job. New messages show
  on Home under "Messages from recruiters" with their links (a questionnaire opens with one tap), a link to the
  conversation on Instahyre and Done; every message stays on the job's page under "Messages". A push says which
  company and role wrote, never the message itself.

## [1.11.0] - 2026-12-19

### Added
- Jobs whose "company site" is really Workday or Greenhouse now go to that robot's queue: Greenhouse short
  links (`grnh.se`), company careers pages that embed a Greenhouse board (`?gh_jid=`, confirmed with Greenhouse's
  public Job Board API before it counts) and Workday's other host (`wd1.myworkdaysite.com`) are recognised when a
  scan finds the job and when LinkedIn or Naukri says "apply on the company site".

### Fixed
- A Greenhouse board added from a job with no company name is named after the board instead of left blank.

## [1.10.1] - 2026-12-19

### Fixed
- The sign-in warning names the right job site: Instahyre, Workday and Greenhouse no longer say "Naukri login expired".

## [1.10.0] - 2026-12-19

### Added
- Update JobiFy from your phone: Profile › App updates shows what's new and updates with one tap. It checks
  GitHub once a day, and a dot on the Profile tab says when an update is ready.
- The update backs up your data first, holds new applications, rebuilds beside the live screens and restarts.
  If the new version doesn't start within 90 seconds, it goes back to the previous version by itself.
- It refuses to start while an application is being sent or a Take over is open, when the copy has local edits
  or its own commits, or when the app isn't running as the background service.
- `scripts/update.sh` (Mac) and `scripts\windows\update.ps1` (Windows) do the same by hand.

### Upgrading to 1.10.0
This is the last update done by hand. On a Mac: `git pull && scripts/update.sh`. On Windows:
`git pull; powershell -ExecutionPolicy Bypass -File scripts\windows\update.ps1`.

## [1.9.5] - 2026-12-19

### Fixed
- Desktop Home: when Needs you is short, Overview, Pipeline and the other sections no longer slide under a tall dispatch board.

## [1.9.4] - 2026-12-19

### Fixed
- Phone: the glass dock no longer sits on top of bottom sheets, so the Next and Save buttons in Answer questions can be tapped again.
- Phone: a job's action bar now sits just above the dock, and the chat bubble moves up so it no longer covers the Skip button.

## [1.9.3] - 2026-12-19

### Fixed
- **A site's queue could freeze for hours.** If the robot's browser stopped answering, one stuck run blocked every
  later apply on that site, a Take over too. A watchdog now checks every minute: a run waiting for the browser
  longer than the longest scan (30 min), or still applying after 15 minutes, is reset, the browser is closed and
  the queue starts again a minute later, with a notification. A job caught mid-apply is marked failed with "check
  whether it was sent" and is never retried by itself. A Take over you are driving is never cut short.
- **Take over waited for a scan to finish.** Asking to take over now stops that site's running scan at once
  (a Workday scan can take 25 minutes); the next scan picks up anything it had not saved.

## [1.9.2] - 2026-12-19

### Changed
- **Home's today tiles show what matters.** Sent (with how many matched), Ready (jobs actually queued to send),
  Replies today, and Needs you, which jumps to the list when tapped. "Left" (room under the daily caps) and
  "Failed" (already shown on the board and in Needs you) are gone.

## [1.9.1] - 2026-12-19

### Changed
- **Liquid glass dock.** The bottom bar on phones (Home, Review, Tracker, Analytics, Profile) floats as a rounded,
  see-through glass bar; the selected tab is a glass lens that glides to the tab you tap.

### Fixed
- **Job-site cards on Home stopped moving.** The Naukri, Workday, LinkedIn... cards drift sideways again and pause
  while you touch them, as before 1.8.0.
- **Job-site status dots lost their glow.** Live sites show their green dot with its soft glow again (amber and red
  too).

## [1.9.0] - 2026-12-19

### Changed
- **New look: Obsidian dark and Editorial light.** Every screen follows one calm design system: near-black obsidian
  surfaces with hairline borders in dark, warm paper with white cards in light, Inter throughout with monospace
  for small labels and numbers, and indigo for actions.
  - A top bar with the JobiFy mark, the version and a one-tap light/dark switch.
  - Home: "N sent today" with what needs you beside it, four tiles (Sent, Failed, Needs, Left) and each job site
    as a row with its status, count and a thin progress bar. Items that need you are clear cards.
  - Tracker: stage dots on each group, cleaner cards, and match scores as small colored badges.
  - Pills, segmented controls, sheets, toasts and the bottom navigation restyled to match. Nothing was removed.

## [1.8.0] - 2026-12-19

### Changed
- **New look: the dispatch board.** The app is redesigned around what the robot did and what needs you.
  - Home opens with a board: one line per job site, one tick per application today (green sent, red failed,
    amber needs you), and a plain headline such as "36 sent today. 4 need you."
  - Jobs are rows with a colored status bar on the left; every color means a status. Each "Needs you" row has one
    clear main button, with Skip and Dismiss as quiet text.
  - New type (Bricolage Grotesque and Instrument Sans, bundled), softer shapes, panels that sit lightly on a faint
    dot grid, no gradients and no all-caps labels. Light and dark themes both updated.
  - Smooth, short motion that follows what you do: screens fade in, sheets slide up and down, the selected tab and
    filter slide into place, skipped rows fold away. All of it turns off when your phone asks for reduced motion.

## [1.7.3] - 2026-12-19

### Fixed
- **"Please complete a questionnaire" emails were missed.** A company asking you to fill in a questionnaire as part
  of your application (Instahyre sends these) now shows on Home as a test to do, like any other assessment.
- **Naukri recruiter cards showed "Naukri" as the company.** The card now shows the recruiting company, taken from
  the email's sender name.

## [1.7.2] - 2026-12-19

### Fixed
- **Recruiter messages sent through Instahyre or Naukri were missed.** A recruiter writing to you via Instahyre
  ("… interested in an opportunity at …") or Naukri's recruiter mail now shows as "Recruiter reached out" on Home.
  The job sites' own alerts, digests and newsletters are still left out.
- **Recruiter emails screen: text squeezed and spilling over.** Each card put the company, role, address and status
  side by side; they now stack under a logo like Tracker cards, and long error text wraps.

## [1.7.1] - 2026-12-19

### Fixed
- **Sending an email showed "500 error".** Pressing Send saved the email but then failed while asking the mailer
  to send it right away, so the app reported an error. The email still went out at the next mail pass. Send now
  works without the error and the email goes right away.

## [1.7.0] - 2026-12-18

### Added
- **"Recruiter reached out" on Home.** A recruiter writing to you about a role at a company you haven't applied to
  (not job alerts, newsletters or job-site mail) now shows as a card with the company, the role, who wrote and the
  email's own words. **Add to Tracker** adds it to the Tracker as Applied, so that company's next emails
  (interview, test, rejection, offer) are matched to it; **Dismiss** hides it. Emails from the last 3 days that
  were set aside before this version are looked at once more. Sorted on this Mac by the local model only;
  nothing happens until you tap, and the app never replies.

## [1.6.1] - 2026-12-18

### Fixed
- **Instahyre: "Submitted — no confirmation seen" when nothing was sent.** If Instahyre's page wasn't ready, the
  click on Apply now did nothing, yet the job was marked as possibly submitted and never tried again. The robot now
  waits for the page to load, watches whether the apply actually goes out, and clicks once more only when nothing
  was sent. If nothing goes out, the job is tried again later. If the apply went out but Instahyre didn't answer,
  the robot reopens the job page and counts it as applied when it shows Applied; it never clicks twice.

## [1.6.0] - 2026-12-17

### Added
- **Skip from Home.** A "Needs answer" card on Home now has Skip next to Answer (a "Failed" card already had it).
  Above the cards, **Skip all failed (N)** and **Skip all needing answers (N)** move every such job to Skipped in
  one go, after asking first.

### Fixed
- **Expired jobs are skipped, not failed.** Naukri's "Job you are looking for is expired" page (the link lands on
  a search list) and Workday's "The page you are looking for doesn't exist" are now read as closed jobs: they go to
  Skipped with "Job closed" instead of failing with "Apply button not found" or "Page is not this job".
- **Workday "How did you hear about us?" lists inside lists.** When an option such as "Job Sites" opens a list of
  its own (LinkedIn, Indeed, Glassdoor…), the robot now chooses inside it by the same rule as before (career site,
  advert, then job board / LinkedIn / Naukri), else "Other", instead of failing with "Could not choose 'Job Sites'".
- **Workday questions that only turn out required at Save and Continue** ("HP needs: Are you located in US?") are no
  longer a dead end: the robot fills them from your saved answers, or asks you once in Needs answer with the
  form's real choices; your answer is remembered for the next company. A question asking for a file other than
  your resume says so and stops; only your resume is ever uploaded.

## [1.5.1] - 2026-12-17

### Fixed
- **Signing in at the Mac uses the real Chrome window again.** On the sign-in page, **Use the real Chrome window**
  un-hides the app's Chrome window for that site and brings it to the front with the login page, so every check
  (press and hold, sliders) works; the page updates by itself once you're in. On a phone the same button is
  **Open Mac screen**, and the window is now brought forward there too (before, it stayed hidden).

## [1.5.0] - 2026-12-17

### Added
- **Open Mac screen** on the phone sign-in page. When a site's check won't work in the live view ("Press and
  hold", slider puzzles), tap it: the phone opens the Mac's real screen in a screen-sharing (VNC) app over
  Tailscale, and you finish signing in in the app's Chrome window with real touch. The sign-in stays open while
  you're away from the app and still closes by itself once you're in. One-time setup (Screen Sharing on the Mac,
  a free VNC app on the phone) is in Help.

## [1.4.0] - 2026-12-17

### Changed
- **Switching Auto-apply on now catches up.** Jobs from that site already waiting in Review (found in the last
  7 days, at or above the profile's minimum score, not a company-site job, invite or duplicate) are queued
  straight away instead of staying in Review. Saving says how many were queued. Older jobs stay in Review.

## [1.3.0] - 2026-12-17

### Added
- **See where every queued job stands.** The Tracker now splits jobs in progress into **Applying now**, **Up next**
  (in the order each site will apply them, with the time of the next one), **On hold** (with the reason, such as
  "Stopped after 3 failures in a row. Tap Resume on Home", outside active hours or the daily limit), **Trying again
  soon** and **Failed**. Each card says the same in one line, so a stuck queue is plain to see.

## [1.2.0] - 2026-12-17

### Added
- **Sign in from your phone** to Naukri, LinkedIn or Instahyre. When a site needs you to sign in, tap **Sign in**
  (on Home, or under Profile › Job sites): the site's login page opens in the app's own window and shows on your
  phone like Take over. Type your details and any code there; it closes by itself once you're in, and waiting
  jobs carry on. No Terminal commands, and the app doesn't need stopping. (Nothing you type is logged or stored,
  and the app never answers a site's checks for you.)

### Changed
- The "LinkedIn needs you to sign in" warnings now point to the **Sign in** button instead of a hidden window.

## [1.1.0] - 2026-12-16

### Changed
- **A cleaner Profile screen**, in four cards: **Job search** (search profiles, resume, answer bank), **Job sites**
  (each site's status, hours and caps; Pacing; Workday and Greenhouse companies; Apify), **Email & AI** (Gmail,
  recruiter emails and follow-ups, the AI switch) and **App** (name, theme, notifications, help, version). Forms
  (tokens, keys, caps, follow-up text, name) stay folded under **Change** until you need them.
- A LinkedIn post's mail-app button is now **Phone mail app (no resume)**: it opens your phone's own mail account,
  which can't attach the resume or be tracked. **Compose with AI** sends from your connected Gmail with the resume.

### Fixed
- An email you compose and **Send** goes **right away** from your Gmail. It used to wait for the next mail pass,
  and with automatic Recruiter emails off (or outside their hours, or paused) it would have waited forever. The
  switch now governs only automatic emails; replies to yours are tracked either way.

## [1.0.0] - 2026-12-16

The first stable release: the whole job hunt in one app on your Mac, used from your phone. From here, a major
version (2.0) is kept for changes that break your setup or data; features come in 1.x and fixes in 1.x.y.

What 1.0 does:
- **Finds jobs** on Naukri (search, recommendations, invites), LinkedIn jobs and posts, Indeed, Instahyre, company
  careers pages, Workday sites and Greenhouse boards; scores each against your profile and filters out the rest.
- **Applies for you** on Naukri, LinkedIn Easy Apply, Workday, Greenhouse and Instahyre, inside your hours and daily
  caps, answering from your answer bank; you can review first, skip, or take over the browser yourself.
- **Tracks everything**: Review, Needs answer, Applied, Interview, Offer, Rejected, with screenshots and history.
- **Recruiter email**: from your template or composed with AI from the post and your resume (asked-for details
  filled from your bank on the Mac), sent from your Gmail with your resume, followed up and tracked.
- **Reads your inbox** (Gmail, read-only) and suggests interviews, shortlists, tests, rejections and offers.
- **Local AI** on your Mac (optional, free, private) or an online provider, switchable in one tap.
- **A smarter answer bank**: synonyms, ranges, merge suggestions, and "Same as …? Use it".

No code changes since 0.11.0.

## [0.11.0] - 2026-12-16

Compose recruiter emails with AI, sent and tracked from the app.

### Added
- **Compose with AI** on a job with a recruiter address, and on a LinkedIn post that asks for an email: a draft from
  the post and your resume (Local or online AI, as switched). If the post lists several roles it picks the one that
  fits your resume. Details the post asks for (CTC, notice period, experience, location...) are filled from your
  answer bank on the Mac: those values never reach the AI. Anything the bank lacks is asked for (and saved to the
  bank when you send). Pick the address (every address in the post is offered), edit, **Rewrite**, **Send**.
- The mail goes from your Gmail with your resume attached and is tracked like the others (sent, follow-up, reply);
  for a post asking for an email, sending it moves the job to **Applied**.

### Fixed
- The email sorter recognises **Shortlisted** emails ("You're shortlisted: AI Architect at Careerfit.ai" was
  dropped because its quote was only two words); it suggests marking the job Interview.
- Email cards show the email's subject (an agency's "Citi Interview" mail under the agency's job), several emails
  with the same news about one job are one card, and a card's tag never shows blank.
- The email sorter checks every 15 minutes (was 30) and reads up to 100 recent emails (was 40, which a busy inbox
  could exceed).
- A LinkedIn post's "reply by email" button opened the phone's mail app, so nothing was tracked; it is now
  **Compose with AI**, with **Open in mail app** kept beside it.

## [0.10.0] - 2026-12-16

The local model at work: recruiter emails sorted, the same job on two sites caught.

### Added
- **Emails about your applications** (Home): every 15 minutes the app reads recent Gmail (read-only) for mail about
  jobs you applied to and sorts it on this Mac with the local model: interview, test, rejection or offer. Each card
  quotes the email's own sentence; **Mark rejected / interview / offer** updates the tracker, **Not right** hides it.
  Nothing changes by itself; a verdict needs the email's own words (invented reasons and invites to apply are
  dropped). Without the local model or Gmail it does nothing, and email text never leaves the Mac.
- **The same job on another site**: a new match at a company where you already applied, queued or acted on a job
  with nearly the same title, or with the same meaning (local model), is never auto-applied; it waits in Review with
  "Looks like the same job you applied to on LinkedIn".

### Fixed
- Experience read from a description with a few more words between the two ("2 to 4 years of relevant Data Science
  experience").

## [0.9.0] - 2026-12-16

Local AI on this Mac, and a smaller answer bank.

### Added
- **Local AI (on this Mac)**: an **Online / Local** switch in Profile › Connections. Local runs a small model through
  Ollama on 127.0.0.1: free, and your resume never leaves the Mac (about 6–12 s per email). The online key and
  model stay saved, so switching back is one tap.
- **Answer bank: "look like the same question"**: entries that ask the same thing in different words are listed for
  merging, by wording (synonyms) and by meaning (a small local embedding model). **Merge** keeps one answer and saves
  the other wording as an alias; **Not the same** is never suggested again. Pairs whose answers would differ
  ("Current" vs "Expected" CTC, "Sales" vs "Service" Cloud, a Yes/No beside a number) are not offered.
- **"Same as …? Use it"** under a new Needs answer question when a saved answer probably fits; one tap uses it and
  the bank learns the wording. Hidden answers are never offered. The robot itself still fills only exact matches.

### Changed
- The bank treats synonyms as one question (GenAI = Generative AI = Gen AI, LLM, NLP, RAG, MLOps, CCTC/ECTC,
  Bangalore = Bengaluru…), and a number answers a range option ("30" days → "0 to 30 days"; "3" years → "2-4 years").
  A number on a shared edge, or in other units, is still asked.

## [0.8.2] - 2026-12-16

### Fixed
- A site whose servers are overloaded (HTTP 502/503/504, e.g. Naukri's apply on 16 Dec) is a temporary failure:
  retried quietly after 10 and 30 minutes, and it no longer stops the site after three in a row.

## [0.8.1] - 2026-12-15

### Fixed
- Source icons didn't show: the server only served the app's top-level files, so the icons
  (in a subfolder) came back as the app's page. Icons now live in `logos/` and are served from there.

## [0.8.0] - 2026-12-15

Instahyre, source icons, and Skip for queued jobs.

### Added
- **Instahyre**: the robot reads your Instahyre *matching* feed (Instahyre's own picks for your profile), filters it through your search profile, and applies with Instahyre's one-click **Apply now**. Starts in Review (turn on auto-apply per profile); 15 a day, 3–8 minutes apart. Sign in once with `.venv/bin/python -m jobapp.portals.instahyre.login`.
- A **queued** job can be skipped from its screen (**Skip**, with Undo back to the queue). A Skip at the moment
  the robot picks the job up wins: the robot claims a job only while it is still queued.
- Home's source cards show each site's own icon (bundled with the app; the letter badge stays for company careers).

## [0.7.0] - 2026-12-15

Indeed jobs, and the browsers' security sandbox back on.

### Added
- Indeed as a job source (through Apify): company-site jobs go to the Workday and Greenhouse robots; "Apply with Indeed" jobs open on Indeed with Mark applied.

### Security
- The app's browsers now keep Chrome's security sandbox on; the automation library had been launching them with it off.

### Fixed
- Answer bank: **Edit** opens the form in place of the row you tapped (scrolled into view), not above
  the list, and editing another row closes the first.
- Answers saved from a pick-from-a-list question are used as written when a site asks the same
  question as a type-in field. Before, the app asked again and again (Naukri, current/expected CTC).

## [0.6.3] - 2026-12-14

Graceful failures: a card says Failed only when the robot really broke.

### Changed
- Every failed apply is sorted into one of four kinds:
  - **Temporary** (internet dropped, a page that didn't load, no response from the site): the job goes
    back to the queue and is retried quietly after 10 minutes, then 30. Only a third failure shows as
    Failed, with "Tried 3 times: …".
  - **Needs you** ("HP needs: Are you located in US?", a file upload, a Workday sign-in): the job goes to
    **Needs answer** with the reason, where **Apply again** and Take over are offered.
  - **Not applicable** (not Easy Apply, with no company link): Skipped.
  - **Broken** (the robot couldn't handle the page): Failed, as before.
- Anything that may already have been submitted is never retried automatically. On LinkedIn, only a
  job page that never opened counts as temporary.
- The safety stop counts **different jobs**: one job failing again and again, or temporary problems,
  never stop a whole site. It still stops after 3 different jobs fail in a row.
- Tapping Apply or Retry yourself clears any quiet-retry wait.

## [0.6.2] - 2026-12-14

### Added
- README: a "Before your first Workday application" checklist of the answers to fill in first.

### Fixed
- Naukri: the new cookie banner ("Consent required") is accepted when it covers a click. It was
  blocking the chat's **Save** button, so chatbot applications failed with a click timeout.
- Workday: a search list that ignores Escape (Verizon's Citizenship) is closed with a click on a plain
  heading after its options are read. Left open, it covered the dropdown next to it (Gender).

### Changed
- Failure messages on cards are one short, plain line (for example "A button on the page couldn't be
  clicked") instead of the browser's multi-line call log. The full text goes to the server log.
- A source stopped after failures in a row shows **Resume** on its card, and that Resume clears the
  stop for that source only. Before, the card offered Pause and only the main Resume cleared it.

## [0.6.1] - 2026-12-14

### Fixed
- Greenhouse: the phone's Country picker is filled from the saved "Country" answer even when it was
  saved as a multiple-choice answer (from a Workday form). Before this, Country was skipped and every
  application failed with "Country: Select a country". If there is no Country answer, the app now asks
  for one before opening the form.
- Greenhouse: the security-code email is found even when Gmail stamps it a fraction of a second
  before the Submit click. The newest code is used when there are several.
- Greenhouse: the robot waits for the form to finish loading before attaching the resume, checks the
  file shows as attached, and refills any field the resume parser cleared.
- Review: a job finished by hand without a confirmation shows **Apply again** instead of an empty
  "Needs answer" card.

## [0.6.0] - 2026-12-13

Free matching and insights: no AI and no paid services.

### Added
- Skill synonyms: a keyword matches a skill's other names, from a built-in list of about 135 groups
  (for example "ML" and "Machine Learning").
- Resume fit: each card in Review shows a fit percentage and up to six skills the job asks for that
  your resume doesn't mention, with a **Best fit** sort.
- Closed-job sweep: scans move Review jobs that Greenhouse or Workday took down to Skipped.
- Analytics by keyword and by company type: applied, replies, interviews and reply rate.
- Naukri recruiter actions: "Application viewed" and "Not shortlisted" from Naukri's Applies page
  reach the Tracker.
- Naukri inbox reads log why each invite was skipped (company and title only).

### Fixed
- Safer closed-job sweeps, paced Workday checks, and recruiter actions only for applied jobs (in
  India time).
- Greenhouse robot review fixes: submitted state, deadline, Take over pause, dedupe, code-mail
  company names.
- Greenhouse EU boards are listed through the one public API host.
- Workday search fields offer the list's own options when the saved answer is missing; Workday
  verification mail is accepted from the company's own domain.
- Apify read timeouts are retried and failed sources retry after 3 hours.
- **Queue all** respects the current minimum score; failed jobs can be skipped.

## [0.5.0] - 2026-12-13

### Added
- Greenhouse: a new source that scans company boards through the public Job Board API, a Greenhouse
  companies screen, and an apply robot. The robot answers from the answer bank before any page opens,
  fills the embedded form, reads the security code from Gmail, stops on a challenge and offers
  Take over.
- Links from LinkedIn and posts are followed through `lnkd.in` short links and ad-tracking redirects
  to the real apply page; Greenhouse links go to the Greenhouse robot.
- Company ratings and tags on job cards.
- Source cards show today's funnel, the next apply, a stuck warning and **Queue all**.
- Review sort switch: Best match or Newest, remembered.
- MIT license and a public README with a setup guide.

### Fixed
- A failed scan no longer holds the apply queue.
- Workday jobs are scored on their description, not the title alone.

## [0.4.0] - 2026-12-11

### Added
- Visual overhaul: a dark-first design, a new Home dashboard with live activity, restyled Review,
  Tracker and Profile screens, a Kanban board and an Analytics page.
- Take over: a live remote browser on your phone, for LinkedIn and company-site jobs. The resume is
  attached and you confirm the submit.
- LinkedIn Apply-link check: a daily check that feeds company sites into the Workday list.
- Resume versions and tailoring previews.
- Interview dates, an Upcoming list and web push notifications.
- Recruiter mail: emails to recruiters with one automatic follow-up and reply tracking, a Mail tracker
  and Gmail send settings.
- Help page with search, and an Ask box grounded in the guide, from a floating chat bubble on every
  screen.
- Naukri Neo's suggested jobs reach Review as "Neo picks" (read only, twice a day).
- Jobs the employer has closed are skipped; a job applies at once after its questions are answered.
- Review: source filter, a compact multi-select filter sheet and a filter count badge.

## [0.3.0] - 2026-12-10

### Added
- Job sources through Apify (free tier): LinkedIn jobs, company careers pages and LinkedIn hiring
  posts, with budget and usage tracking.
- LinkedIn Easy Apply robot, capped at 10 a day with 5–15 minute gaps, and a login helper for the
  app's LinkedIn browser profile.
- Naukri Recommended Jobs tabs are read during scans.
- Redesign phase 1: design tokens, four-tab navigation, a Profile hub, Home with Needs you, today and
  pipeline, Review search, filters and segments, a Job details page with step-by-step answers, and a
  Tracker with swipe to change status and Undo.
- Each job shows where it was found.

## [0.2.0] - 2026-12-08

### Added
- Workday: watched companies, discovery through each careers page's JSON with per-company backoff,
  and an apply robot that creates the account, verifies it through Gmail and fills each step from the
  answer bank (dates with a picker, "I currently work here").
- Gmail connection (read-only) for Workday verification links.
- Naukri → Workday handoff, routing and cross-portal dedupe.
- Naukri invites: Pro invites from the last 2 days are read, matched by hard rules and applied from
  the inbox.
- Workday companies and Connections screens.

### Fixed
- Sign-in on the Mac returns to `127.0.0.1`; sign-in from the phone returns to the Tailscale URL.
- Saved answers are not asked again for questionnaire choices listed without options.

## [0.1.0] - 2026-12-04

First version.

### Added
- Owner-only Google sign-in; the server listens on `127.0.0.1` only.
- Search profiles with matching, scoring, a minimum CTC and company-type filters.
- Naukri discovery on a randomized schedule with pacing and active hours.
- Answer bank with aliases and a careful matcher that asks instead of guessing.
- Paced apply queue with a daily cap, pause, login handling and auto-queue on match.
- Naukri apply through the job page and its chatbot.
- Phone-friendly PWA: Home, Review, Tracker, application details, Profiles, Answer bank and
  Settings.
- launchd service and a setup guide.

[Unreleased]: https://github.com/As-anonymus/JobiFy/compare/v1.7.0...HEAD
[1.7.0]: https://github.com/As-anonymus/JobiFy/compare/v1.6.1...v1.7.0
[1.6.1]: https://github.com/As-anonymus/JobiFy/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/As-anonymus/JobiFy/compare/v1.5.1...v1.6.0
[1.5.1]: https://github.com/As-anonymus/JobiFy/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/As-anonymus/JobiFy/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/As-anonymus/JobiFy/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/As-anonymus/JobiFy/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/As-anonymus/JobiFy/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/As-anonymus/JobiFy/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/As-anonymus/JobiFy/compare/v0.11.0...v1.0.0
[0.11.0]: https://github.com/As-anonymus/JobiFy/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/As-anonymus/JobiFy/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/As-anonymus/JobiFy/compare/v0.8.2...v0.9.0
[0.8.2]: https://github.com/As-anonymus/JobiFy/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/As-anonymus/JobiFy/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/As-anonymus/JobiFy/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/As-anonymus/JobiFy/compare/v0.6.3...v0.7.0
[0.6.3]: https://github.com/As-anonymus/JobiFy/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/As-anonymus/JobiFy/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/As-anonymus/JobiFy/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/As-anonymus/JobiFy/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/As-anonymus/JobiFy/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/As-anonymus/JobiFy/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/As-anonymus/JobiFy/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/As-anonymus/JobiFy/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/As-anonymus/JobiFy/releases/tag/v0.1.0
