# Workday apply-flow fixtures (scrubbed)

These come from one manual apply recorded on 2026-12-05 by `python -m jobapp.portals.workday.apply_recorder`:

- Tenant: Expedia Group, `expedia.wd108.myworkdayjobs.com`, tenant `expedia`, site `search`
- Job: "Data Scientist III – Loyalty Analytics", `R-111579-1`
- Path: Autofill with Resume → Create Account → My Information → My Experience → Application Questions → Voluntary Disclosures → Review → Submit

Observations and selectors are in `docs/workday-apply-notes.md`. The `#NN` numbers below are snapshot and response numbers in the raw recording, which is not committed.

## DOM snapshots (`page.content()`)

| File | Source | What it shows |
|---|---|---|
| `01_job_start_application_popup.html` | #42 | Job page (signed out) with the "Start Your Application" popup: `autofillWithResume`, `applyManually`, `useMyLastApplication` links |
| `02_create_account.html` | #105 | Create Account form, empty: `email`, `password`, `verifyPassword`, `createAccountCheckbox`, `click_filter`, `beecatcher` honeypot. Progress shows 7 steps. |
| `03_autofill_resume_empty.html` | #129 | Autofill with Resume step (signed in), before upload: `resumeUpload`, `file-upload-input-ref` |
| `04_autofill_resume_uploaded.html` | #133 | Same step after upload: `file-upload-successful`, `delete-file` |
| `05_my_information.html` | #159 | My Information right after autofill: wrong-case name with "Alerts Found" / `inputAlert`, wrong Address Line 1 and phone (values scrubbed), required `source` dropdown empty, Country Phone Code prompt pill |
| `06_my_information_listbox_open.html` | #161 | Same, with the "How Did You Hear About Us?" listbox open: popper `ul[role=listbox] li[role=option][data-value]` at the end of `body` |
| `07_my_experience.html` | #201 | My Experience after autofill: 1 work experience (date spinbuttons), 1 education with **Degree empty** and Field of Study empty, 15 suggested skill pills, Resume/CV, Websites, LinkedIn (empty) |
| `08_my_experience_field_of_study_search.html` | #218 | Same step with the Field of Study prompt open showing "Search Results (5)" (`responsiveMonikerPrompt`, `activeListContainer`, `promptLeafNode`, `radioBtn`) |
| `09_application_questions.html` | #245 | Application Questions, all 9 unanswered (6 dropdowns, 3 textareas) |
| `10_application_questions_listbox_open.html` | #247 | Same, first question's listbox open (Yes / No) |
| `11_voluntary_disclosures.html` | #279 | Voluntary Disclosures, unanswered: `gender` dropdown and required `acceptTermsAndAgreements` checkbox |
| `12_review.html` | #306 | Review step: all values replaced, Submit button |
| `13_success_candidate_home.html` | #385 | Candidate Home after Submit: `candidateHomeTaskModal` "Application Submitted", applications table row |
| `14_sign_in_chooser.html` | Haleon #105 | **Second tenant** (Haleon, `gsknch.wd3.myworkdayjobs.com`): after Apply → Autofill with Resume, a sign-in chooser in `signInContent`: `AppleSignInButton`, `GoogleSignInButton`, `LinkedInSignInButton`, "OR", `SignInWithEmailButton`. Not seen on Expedia. |
| `15_sign_in_email.html` | Haleon #106 | The email Sign In form after "Sign in with email": `email`, `password`, the `click_filter[aria-label="Submit"]` overlay over the hidden `signInSubmitButton` (tabindex -2, aria-hidden), `createAccountLink`, `forgotPasswordLink`, `beecatcher` |

### Processing applied to every snapshot

- Removed: `<script>`, `<style>`, `<noscript>`, `<link>`, `<meta>`, comments, `style=""` attributes, and the hashed `css-*` class tokens.
- Collapsed: SVG bodies to `<svg></svg>`. Inline `data:` image URIs became `data:,`. The third-party tracking images inside `pixelTracking` were dropped.
- Kept intact: every `data-automation-id`, `data-fkit-id`, `id`, `name`, `for`, `aria-*`, `role`, `value` structure, plus Workday reference ids. The reference ids are 32-hex option ids such as the Country, Phone Device Type and answer ids, which are tenant metadata.

Fixtures 14 and 15 come from a second, passive recording (2026-12-05) of the owner creating a Haleon account by email. Haleon's Create Account form (#107–#126) matched `02_create_account.html` except that it had **no privacy checkbox**. Haleon needed no email verification: the next page was `applyFlowAutoFillPage` (#130). Both snapshots were taken signed out, before anything was typed. They were scrubbed the same way as below, and the honeypot's per-render uuid became `<uuid>`. A leak grep for the owner's name, email, phone and city found nothing.

## JSON responses (recorder wrapper `{url, method, status, request_post_data, body}`)

| File | Source | Content |
|---|---|---|
| `account_configuration.json` | #102 | Password rules and account consent label |
| `applyflowpages_signed_out.json` | #98 | The 7 apply pages, plus My Experience section flags |
| `canapplycontinue.json` | #121 | `{canApply, canContinue}` before applying |
| `namedefinition.json` | #148 | Name field definitions for India (required first/last) |
| `source_definition.json` | #154 | "How Did You Hear About Us?" definition (`required`, `promptUrl`) |
| `sources_values.json` | #157 | The 7 source options |
| `workexperience_definition.json` | #188 | Work experience schema (required `jobTitle`, `companyName`, `startDate`) |
| `education_definition.json` | #198 | Education schema (required `degree`, `schoolName`) |
| `degrees_values.json` | #200 | Degree options |
| `fields_of_study_search.json` | #217 | `fieldsOfStudy?search=computer` results (5) |
| `questionnaire.json` | #239 | **The 9 primary questions with `possibleAnswers`, `required` and `type`** |
| `questionnaire_definition.json` | #243 | Questionnaire `required[]` and labels |
| `gender_values.json` | #280 | Gender options |
| `finalize.json` | #310 | Submit response |
| `applications_after_submit.json` | #378 | Active applications list after submit |

## What was scrubbed

Every value below became a `<...>` placeholder. In text nodes the placeholder is HTML-escaped (`&lt;value&gt;`) so it stays text. In attribute values it is literal.

- **Owner's name**, any case: `<full-name>`, `<first-name>`, `<last-name>`, and the inputs `value="<firstName>"` / `"<lastName>"`.
- **Email**: `<email>`. It appears in the signed-in header and the read-only email field.
- **Phone**, all formats: `<phone>` / `value="<phoneNumber>"`.
- **Address**: `value="<addressLine1>"`, `value="<city>"`.
- **Work history**: job title, company, work location and the role description text (`<role-description>`); start month and year (`<month>`, `<year>`, including `aria-valuenow` and the hidden "current value is" text).
- **Education**: school (`<schoolName>`), GPA (`<gradeAverage>`).
- **Skills**: the 15 suggested skill pills reveal the resume. Their text, `data-automation-label`, `aria-label` and `pill-…` ids are now `<skill>` / `<skill-id-N>`. The "(Suggested)" marker is kept.
- **Resume**: the file name (`<resume-file-name>`) and file size (`<size>`).
- **Typed or chosen answers**: the Field of Study search text (`<search-text>`). Every value on Review (`<value>`) covers source, name, address, email, phone, all experience and education values, LinkedIn URL, all 9 question answers (salary, notice period and so on) and gender. The questions and disclosures snapshots were taken before any answer was chosen.
- **LinkedIn URL**: scrubbed. The generic example in Expedia's own label (`https://www.linkedin.com/in/YOURNAME`) is kept.
- **Ids**: the job-application id (`<application-id>`), person id, candidate id and submitted-application id. `workexperience_definition.json` `request_post_data` became `<scrubbed>`.
- **Password**: the create-account snapshot is the empty form. No password value appears in any fixture.
- **Not present**: no cookies, tokens or CSRF values. The session token sat only in `<script>` tags, and those were removed.

Kept on purpose: all question texts, option lists, labels, automation ids, and Expedia's public text (privacy notices, including `privacy@expedia.com`, "Our email domain is @expediagroup.com"). Also kept: the country "India" and phone code "India (+91)". These are the tenant's reference values for the job's country, and the step structure needs them.

## 16_haleon_my_information_source.html (Haleon, 2026-12-06)

Copied from the DOM saved by the live Haleon failure. It contains three fields:
- `formField-source`, the "How Did You Hear About Us?" prompt;
- `formField-candidateIsPreviousWorker`, a fieldset/legend radio group with aria-required on the group;
- `formField-legalName--firstName`.

Scrubbing:
- **Removed:** classes, styles, svg bodies, and closing tags left without a match.
- **Replaced:** uuids became `haleonSourcePrompt` or `<id>`.
- **Emptied:** the source pill "Haleon Careers Site" was taken out, so the prompt starts empty.
- **Placeholder:** the given-name value is now `<firstName>`.

The leak grep (ownerid, asha, rao, gmail.com, 84050, pune) found 0 hits.

## 17_job_continue_application.html (Cisco, 2026-12-08)

This is the Cisco job page (tenant cisco, site Cisco_Careers) for a job that already has a saved draft. Instead of `adventureButton` "Apply", it shows `a[role=button][data-automation-id="continueButton"]` "Continue Application", which links to the job URL + `/apply`.

Scrubbing:
- **Removed:** scripts, styles, comments, link/meta tags, classes and style attributes.
- **Collapsed:** svg bodies.
- **Replaced:** `data:` URIs became `data:,`, and uuids became `<uuid>`.
- **Owner data:** the signed-in email became `owner@example.com`.

The leak grep (ownerid, asha, rao, gmail.com, 84050, pune) found 0 hits.

## 18_haleon_date_month_year.html (Haleon, 2026-12-08)

This is the Work Experience "From" field from Haleon's My Experience, copied from the saved failure DOM. It is the real markup of Workday's segmented date spinbuttons:
- `dateInputWrapper` holds `dateSectionMonth-display` "MM" over `dateSectionMonth-input[role=spinbutton]`, then "/", then `dateSectionYear-display` "YYYY" over `dateSectionYear-input`;
- the field also has a hidden "current value is MM/YYYY" and a `dateIcon` calendar button. The calendar button is never used.

Scrubbing:
- **Removed:** classes and styles.
- **Collapsed:** svg bodies.
- **Renumbered:** the section index 68 became 1.

The field held no personal data. The leak grep found 0 hits.

## 19_haleon_resume_cv_empty.html (Haleon, 2026-12-08)

This is the Resume/CV section of My Experience on a draft that was resumed past Autofill, so nothing is attached. It is copied from the saved failure DOM, and it is the real markup:
- `formField-` (with an empty key) carries `data-fkit-id="resumeAttachments--attachments"` and the label "Upload a file (5MB max)*";
- inside it, `attachments-FileUpload` holds the drop zone, `select-files` and `input[data-automation-id=file-upload-input-ref][type=file][multiple]`;
- Workday's error "The field Upload a file (5MB max) is required…" is kept.

Scrubbing:
- **Removed:** classes, styles and the colour attribute.
- **Collapsed:** svg bodies.

The section held no personal data. The leak grep found 0 hits.

## 20_haleon_currently_work_here.html (Haleon, 2026-12-08)

This is Work Experience 1 from My Experience, copied from the saved DOM. It holds the optional "I currently work here" checkbox (`formField-currentlyWorkHere`: `input[type=checkbox][aria-checked=false][aria-required=false]`, with a `label[for]` and no asterisk), followed by the "From*" and "To*" segmented month/year widgets (`startDate` and `endDate`).

Scrubbing:
- **Blanked:** the owner's dates, reset to the empty MM/YYYY state.
- **Omitted:** Job Title and Company.
- **Removed:** classes and styles.
- **Collapsed:** svg bodies.
- **Renumbered:** index 4 became 1.

The leak grep found 0 hits.
