# Workday apply flow: observed notes

Source: one manual apply recorded on 2026-12-05 with `python -m jobapp.portals.workday.apply_recorder`. It used Expedia Group (host `expedia.wd108.myworkdayjobs.com`, tenant `expedia`, site `search`), job "Data Scientist III – Loyalty Analytics", `jobPostingId` `Data-Scientist-III---Loyalty-Analytics_R-111579-1`, reached through a Naukri → Workday handoff. The owner picked **Autofill with Resume**, created a new account, and submitted. The application landed in Candidate Home as "Application Received".

- Scrubbed fixtures are in `tests/fixtures/workday/apply/` (see its README).
- Evidence numbers like `#159` are snapshot or response numbers from the raw recording, which is not in the repo.
- The owner applied by hand. Anything not listed under a heading as observed is **unobserved**.
- Workday renders with React. `page.content()` serialises controlled-input values into the `value` attribute, so fixture values match what the page held. In a live page, read the `.value` / `.checked` properties anyway.

## 0. Global page anatomy (every apply-flow step)

| What | Selector | Evidence |
|---|---|---|
| Apply-flow root | `[data-automation-id="applyFlowPage"]` | #100 onward |
| Job title on apply pages | `h2[data-automation-id="jobTitleHeading"]` | all |
| Progress bar | `ol[data-automation-id="progressBar"]` with `li[data-automation-id="progressBarCompletedStep" \| "progressBarActiveStep" \| "progressBarInactiveStep"]`. Each `li` has two `label`s: `"current step 2 of 6"` (aria-live) and the step name. | all |
| **Step title** | The first `h3[tabindex="-1"]` under `main` (e.g. `Autofill with Resume`, `My Information`, `My Experience`, `Application Questions`, `Voluntary Disclosures`, `Review`). The label inside `progressBarActiveStep` says the same. | all |
| **Step content container** (most reliable step marker) | `applyFlowAutoFillPage`, `applyFlowMyInfoPage`, `applyFlowMyExpPage`, `applyFlowPrimaryQuestionsPage`, `applyFlowVoluntaryDisclosuresPage`, `applyFlowReviewPage` (all `data-automation-id`) | #129, #159, #194, #245, #279, #306 |
| Loading overlay between steps | `[data-automation-id="applyFlowLoadingPage"]` | #141 |
| "Required" legend | `<div><abbr>*</abbr> Indicates a required field</div>` under the h3 (not on Review) | all form steps |
| Footer | `[data-automation-id="pageFooter"]` | all |
| Next / Save and Continue / Submit | **One button for all three:** `button[data-automation-id="pageFooterNextButton"]`. Its text is `Continue` on Autofill, `Save and Continue` on the form steps, and `Submit` on Review. | #129, #159, #306 |
| Back | `button[data-automation-id="pageFooterBackButton"]` (absent on the first step) | #141 onward |

**Step-transition gotcha (#141):** after clicking Continue, the h3 switches to the next title ("My Information") *while the old step's content is still in the DOM*. The Next button also gets `disabled=""` and `applyFlowLoadingPage` shows. While saving, Next stays `disabled=""` (#177, #289). Treat a step as ready only when all of these hold: the content container's automation id has changed, `applyFlowLoadingPage` is absent, and `pageFooterNextButton` is not disabled. Do not rely on the h3 alone.

**Progress step count changes after sign-in.** Signed out it is 7 steps (`Create Account/Sign In`, `Autofill with Resume`, `My Information`, `My Experience`, `Application Questions`, `Voluntary Disclosures`, `Review`) (#105). After sign-in the first one drops and it is 6 (#124 onward). JSON `applyflowpages` (#98 signed out, #123 signed in) lists the same pages.

## 1. Job page and the apply-mode choice

- Job page: `h2[data-automation-id="jobPostingHeader"]` holds the title. The requisition is at `[data-automation-id="requisitionId"] dd`, which reads **`R-111579`**. The URL / `jobPostingId` ends in **`_R-111579-1`**: the posting suffix `-1` is not in the requisition id. JSON `jobPostingInfo.jobReqId` = `R-111579` and `jobPostingId` = `...R-111579-1` (#38). Compare requisition ids on `jobReqId`, or strip the trailing `-<n>`.
- Apply button: `a[data-automation-id="adventureButton"]` (text `Apply`, `role="button"`). Its href is `<host>/en-US/search/job/<location-slug>/<jobPostingId>/apply` (#41).
- Clicking it opens a popup (#42): `[data-automation-id="wd-popup-frame"][role="dialog"][aria-label="Start Your Application"]` with three **links**:
  - `a[data-automation-id="autofillWithResume"]` → `.../apply/autofillWithResume`
  - `a[data-automation-id="applyManually"]` → `.../apply/applyManually`
  - `a[data-automation-id="useMyLastApplication"]` → `.../apply/useMyLastApplication`
  - Close: `button[data-automation-id="closeButton"]`.
  - These are plain hrefs, so the filler can click the link or go straight to the `/apply/autofillWithResume` URL.
- **The owner used Autofill with Resume.** JSON `applyflowpages?applyDetail=autofillWithResume` (#98) confirms it.
- Job JSON `jobPostingInfo.includeResumeParsing: true` means Autofill is offered. `canApply: true`. `questionnaireId: be9d22a83c52100160d159b2ae260000` is the primary questionnaire (#38/#95).
- Apply Manually and Use My Last Application: unobserved.

## 2. Create Account / Sign In (step 1 of 7, signed out)

Container: `[data-automation-id="signInContent"]`, `h3#authViewTitle` = `Create Account`. The form is `form[data-automation-id="signInFormo"]` (sic, with the trailing "o") (#105).

| Field | Wrapper | Control | Notes |
|---|---|---|---|
| Email Address * | `formField-email` | `input[data-automation-id="email"][type=text]`, `autocomplete=email`, `aria-required=true` | |
| Password * | `formField-password` | `input[data-automation-id="password"][type=password]`, `autocomplete=new-password` | |
| Verify New Password * | `formField-verifyPassword` | `input[data-automation-id="verifyPassword"][type=password]` | |
| Privacy consent | `formField-` (empty suffix) | `input[data-automation-id="createAccountCheckbox"][type=checkbox]` | Label (after the box): "I have read the Expedia Group Global Staffing Privacy Policy." It is not marked required in the DOM, but JSON `account/configuration` (#102) returns it as `consentInfo.label`, so treat it as required. `createAccountExpandButton` ("Read More") only expands the notice. |
| **Submit** | `noCaptchaWrapper` | **Click `div[data-automation-id="click_filter"][role="button"][aria-label="Create Account"]`**. The real `button[data-automation-id="createAccountSubmitButton"]` has `tabindex="-2" aria-hidden="true"` and sits under the click filter. | |
| Honeypot | | `input[data-automation-id="beecatcher"][name="website"]`, labelled "This input is for robots only". **Never fill it.** | |
| Switch to sign-in | | `button[data-automation-id="signInLink"]` ("Already have an account? Sign In") | |
| Forgot password | | `button[data-automation-id="forgotPasswordLink"]` | |

- Password rules, shown in `passwordRulesList` and in JSON `account/configuration` `passwordRules` (#102): min 8, alphabetic, special, numeric, uppercase, lowercase. The app's 16-character generator satisfies them.
- `authproviders` (#104) returned only `EMAIL_PASSWORD`, so there is no SSO.
- **Email verification: NOT required on this tenant.** #116 (form filled) is followed directly by #124: same second, header signed in (`utilityButtonAccountTasksMenu` shows the email), progress now 6 steps, Autofill step loading. `userprofile` (#118) returned `hasPassword: true`. There was no verify page and no "check your email" text. Whether other tenants require it is unobserved. Keep the Gmail path for them.
- The account-creation request itself was not among the captured `/wday/` JSON responses (unobserved).
- The **Sign In form** (existing account) is unobserved. Expect the same `email` / `password` automation ids, but verify.
- Signed-in header: `[data-automation-id="utilityButtonAccountTasksMenu"] button` shows the account email. `utilityButtonSignIn` (signed out) disappears. This is a usable "signed in" marker.

### 2a. Second tenant: Haleon sign-in chooser (observed 2026-12-05, `gsknch.wd3.myworkdayjobs.com`)

- After Apply → Autofill with Resume, Haleon shows a **chooser** inside `signInContent` (`h2#authViewTitle` "Sign In"). It has `AppleSignInButton`, `GoogleSignInButton` and `LinkedInSignInButton`, then "OR" and `button[data-automation-id="SignInWithEmailButton"]` (fixture `14_sign_in_chooser.html`). The app clicks only the email button.
- The **email Sign In form** (`15_sign_in_email.html`) is `signInFormo` with `email`, `password` (`autocomplete=current-password`) and no `verifyPassword`. Its submit is the `click_filter[aria-label="Submit"]` overlay inside `noCaptchaWrapper`. The real `signInSubmitButton` is `tabindex=-2 aria-hidden` underneath, the same pattern as Create Account. "Don't have an account yet?" is `button[data-automation-id="createAccountLink"]`.
- Haleon's Create Account matched §2 except that it had **no privacy checkbox**. No email verification was needed: the next page was `applyFlowAutoFillPage`.
- The sign-in error and the verify-email page are still unobserved.

### 2b. Haleon My Information (screenshot only, 2026-12-05; NO DOM yet)

- Save and Continue stayed on My Information with an Errors panel: "How Did You Hear About Us?" (a prompt, ☰ icon),
  "Have you worked for Haleon in the past?" (Yes / No **radio group**) and "Postal Code", each "is required and must
  have a value". Name labels are "Given Name(s)" / "Family Name".
- Round-3 handling, all on unobserved DOM: radio groups read as a choice (label from legend / aria-labelledby / the
  non-radio label); required from any marker shape (`*` in abbr/span or at the end of the label, `aria-required` on
  control / group / radio, `required`); names recognised by label; owner decisions A ("worked for <company> before?" →
  seeded "No") and B (source: career site, then advert, then job board); a step with controls but no fields read
  fails instead of continuing; the page HTML (scripts stripped, passwords blanked) is saved next to the failure
  screenshot so the next failure brings the DOM.

## 3. Autofill with Resume (step 1 of 6 once signed in)

Container `applyFlowAutoFillPage` (#129):
- Text: "Upload either DOC, DOCX, HTML, PDF, or TXT file types (5MB max)".
- Upload widget `[data-automation-id="resumeUpload"]`:
  - Drop zone `file-upload-drop-zone`.
  - Button `button[data-automation-id="select-files"]` ("Select file").
  - **File input `input[data-automation-id="file-upload-input-ref"][type=file]`** (single). Use `set_input_files` on it.
- Upload progress (#131): `file-upload-item` shows `file-upload-item-name`, size, `file-loading-dots`, and `ariaLiveMessage` reading "`<file> loading`".
- **Upload done (#133):** `[data-automation-id="file-upload-successful"]` ("Successfully Uploaded!"), `ariaLiveMessage` reading "`<file> successfully uploaded`", and a `button[data-automation-id="delete-file"]`.
- JSON in between: `POST /wday/calypso/cxs/common/expedia/scanfile` → `{"diagnosis":"clean"}` (#132), then `POST .../jobapplication/<appId>/resumeattachments` (#136).
- Then `pageFooterNextButton` ("Continue"). The parse result is not visible on this page. **Parse completion shows only as the next step (My Information) rendering with prefilled inputs** (#159). No separate parse JSON response was captured (unobserved).
- The application id is created when the flow starts: `POST /wday/cxs/expedia/jobpostings/<jobPostingId>/jobapplications` → `{"id": "<appId>"}` (#125).

## 4. Field kinds: DOM structure (applies to every form step)

All standard fields share a wrapper `div[data-automation-id="formField-<key>"][data-fkit-id="<section>--<key>"]`. Ids are `<section>--<key>`, e.g. `name--legalName--firstName` and `phoneNumber--phoneType`. In repeating sections the section has an instance number that changes between renders: `workExperience-185--jobTitle` became `workExperience-297--...` on Review. **Select by `formField-<key>` within the section group, never by numeric id.**

**Label association**
- Standard: `<label for="<control id>">`, with the text in a `span`.
- Questionnaire: `<fieldset><legend><div id="rich-labelNNN"|"label-<qid>"><div data-automation-id="richText"><p>...` with no `<label>`. Take the legend's text without the `*`.
- Date: `<fieldset><legend><label id="labelNNN">`.
- File (My Experience): `label#labelNNN`, referenced by `aria-labelledby` on `attachments-FileUpload`.

**Required marking**
- Standard: `<abbr aria-hidden="true">*</abbr>` inside the label span, plus `aria-required="true"` on input, textarea, checkbox and the prompt input.
- Listbox buttons carry no `aria-required`. Their `aria-label` ends with ` Required`, e.g. `"How Did You Hear About Us? Select One Required"`.
- Questionnaire: `<abbr title="required">*</abbr>` inside the legend `p`, and the button `aria-label` ends ` Required`. The JSON definition `required[]` (#243) agrees.
- Optional fields show no abbr and `aria-required="false"`.

| Kind | Structure | Current value | Options | Evidence |
|---|---|---|---|---|
| **text** | `input[type=text]` with `id`/`name` | `value` | – | #159 |
| **textarea** | `textarea#<id>` (Role Description, questionnaire Text questions) | text content | – | #194, #245 |
| **dropdown** (single choice) | `button[aria-haspopup="listbox"][name=<key>][id=<section>--<key>]` followed by a sibling `<input type="text" value="<optionId>">` (no id, name or label: **skip it when reading fields**) | Button text (`Select One` when empty). Button `value` attribute = selected option id (`""` when empty). The `aria-label` is "`<label> <current text>[ Required]`". | **Only after a click.** The button gets `aria-expanded="true"` and `aria-controls="<listId>"`. A popper is appended at the end of `body`: `div[data-popper-placement] ul[role="listbox"]#<listId> > li[role="option"][data-value="<optionId>"] > div` (text). The first `li` is the placeholder `data-value=""` `aria-disabled="true"` "Select One". Clicking an `li` closes the popup and sets the button (#161→#163). | #160–#163, #247–#248, #281–#282 |
| **single-select prompt** (Country Phone Code, Field of Study) and **multi-select prompt** (Skills) | `div[data-automation-id="multiSelectContainer"][data-uxi-widget-type="multiselect"]` > `multiselectInputContainer` > `input` (no `type` attribute, `placeholder="Search"`, `id=<section>--<key>`, `aria-required`) + `promptAriaInstruction` + `promptIcon` | Selected items are pills: `ul[data-automation-id="selectedItemList"] li[data-automation-id="menuItem"] div[data-automation-id="selectedItem"][role=option] p[data-automation-id="promptOption"][data-automation-label="<text>"]`, each with a `DELETE_charm`. `promptAriaInstruction` reads "`0 items selected`" / "`1 item selected, India (+91)`" / "`15 items selected`". **The input's `value` is the search text, not the selection.** | Click the input to open the popper `div[data-automation-id="responsiveMonikerPrompt"][data-associated-widget="<multiSelectContainer id>"]` (`data-automation-type="singleSelectPrompt"` for Field of Study). It is `aria-busy="true"` while loading (#203). Then `[data-automation-id="activeListContainer"][role="listbox"] > div[role=option][data-automation-id="menuItem"][aria-selected]`, each with `div[data-automation-id="promptLeafNode"]` holding `input[data-automation-id="radioBtn"][type=radio]` and `div[data-automation-id="promptOption"][data-automation-label="<text>"]`. **The list is virtualised:** 13 of 338 rendered (#205). Typing letters only scrolls the list client-side, with no request (#206–#216). The server search `GET .../values/educations/fieldsOfStudy?search=<text>` (#217) gives a header `multiSelectHeader` > `promptTitle` "Search Results" "(5)" (#218), consistent with Enter after typing (key not recorded). Clicking an option closes the popper and adds the pill (#220). | #159, #194, #203–#224 |
| **checkbox** | `input[type=checkbox][id][name]` with `aria-checked="true\|false"` (the attribute tracks state; `checked=""` appeared only on autofilled "I currently work here"). The label is `label[for]` before the box. Exceptions: the create-account box has its label after it, and `phone-sms-opt-in` has none. | `aria-checked` / `.checked` | – | #159, #194, #279, #283 |
| **date** (month/year) | `formField-startDate` > `fieldset` > `div[data-automation-id="dateInputWrapper"][role=group]` with `input[role=spinbutton][data-automation-id="dateSectionMonth-input"]` and `dateSectionYear-input` (`aria-valuenow`, `value`), display divs `dateSectionMonth-display` / `dateSectionYear-display`, a hidden `div#hiddenDateValueId-…` "current value is M/YYYY" (fixture: `<month>/<year>`), and calendar `div[data-automation-id="dateIcon"][role=button]` | spinbutton values | – | #194 |
| **radio group** (as a form field) | Unobserved. The only radios seen are `radioBtn` inside prompt popups. | | | |
| **file** | `[data-automation-id="attachments-FileUpload"]` (My Experience, `multiple`) or `resumeUpload` (Autofill), with `input[data-automation-id="file-upload-input-ref"][type=file]` | `file-upload-item-name` entries | – | #129, #194 |
| **read-only** | `span#emailAddress` in My Information (no `formField-`), and every value `span[id]` on Review | text | – | #159, #306 |

- **Inline errors are unobserved.** No snapshot had `aria-invalid="true"` or an error banner. The owner never submitted an invalid step.
- **Alerts were observed (#159–#166).** They are warnings, not errors:
  - A collapsible "Alerts Found" block: `h3 > button[aria-expanded]` + `[data-automation-id="alertHeading"] ol li button` (field name) + hint `div`.
  - Per field: `p[data-automation-id="inputAlert"]` reading "Alert: Verify that the field Given Name(s) is correctly capitalized because it contains more than 2 capital letters.", linked by the input's `aria-describedby`.
  - Alerts cleared as soon as the owner retyped the values (#167). Whether an alert blocks Save and Continue is unobserved.

## 5. My Information (`applyFlowMyInfoPage`, #159 → #177)

| Label | `formField-…` | Kind | Req | After autofill (#159) |
|---|---|---|---|---|
| How Did You Hear About Us? | `source` | dropdown, 7 options: Campus Team Referral, Company Career Site, Current Contingent Worker, Former Employee, I am an employee, I know someone in the company, Job Advert/Job Board | yes | empty (owner picked one, #163) |
| Country | `country` | dropdown | yes | India preset |
| Given Name(s) | `legalName--firstName` | text | yes | resume name in ALL CAPS + alert |
| Family Name | `legalName--lastName` | text | yes | ALL CAPS + alert |
| Local Given Name(s) / Local Family Name | `legalName--firstNameLocal` / `legalName--lastNameLocal` | text | no | empty |
| I have a preferred name | `preferredCheck` | checkbox | no | unchecked |
| Address Line 1 / City / Postal Code | `addressLine1` / `city` / `postalCode` | text | no (India address definition `required: []`, #149) | Line 1 = resume headline (wrong); city from resume |
| Email Address | (read-only `span#emailAddress`) | – | – | account email |
| Phone Device Type | `phoneType` | dropdown (Business / Mobile / Telephone) | yes | Mobile preset |
| Country Phone Code | `countryPhoneCode` | single-select prompt | yes | "India (+91)" pill |
| Phone Number | `phoneNumber` | text | yes | `+91-` + number (wrong) |
| Phone Extension | `extension` | text | no | empty |
| SMS opt-in | – (`input[data-automation-id="phone-sms-opt-in"]`, no label; link `phone-terms-and-condition-link`) | checkbox | no | unchecked |

**Owner-observed autofill problems (all on this step):**
1. Name came in the wrong case (ALL CAPS). The owner fixed it to normal capitals. Workday flags this with the "correctly capitalized" alert.
2. Address Line 1 got the resume heading. The owner cleared it. It is optional.
3. Phone Number got a `+91-` prefix although Country Phone Code is a separate field. The owner removed it and typed the bare 10 digits. On save Workday stored it as national format `0xxxxx xxxxx` (#174 response, #177).
4. "How Did You Hear About Us?" is required and was not autofilled.

On Save and Continue the page POSTs `source`, `phonenumber`, `name`, `address` under `/wday/calypso/cxs/jobapplication/expedia/jobapplication/<appId>/…` and `PUT .../package/<appId>/validate` (#172–#176).

## 6. My Experience (`applyFlowMyExpPage`, #194 → #224)

Each section is `div[role="group"][aria-labelledby="<Section>-section"]` with `h4#<Section>-section`. Sections are `Work-Experience`, `Education`, `Languages`, `Skills`, `Resume/CV`, `Websites`, `Social-Network-URLs`.

**Repeating sections**
- Each entry is `div[role="group"][aria-labelledby="<Section>-<n>-panel"]` with `h5` "Work Experience 1" and a **Delete** `button` (text "Delete", no automation id) next to the h5.
- **Add** is `button[data-automation-id="add-button"]` inside the section group. Its text is "Add Another" when entries exist and "Add" when the section is empty (Languages, Websites). Every section uses the same automation id, so scope by section.
- Autofill created **1** work experience and **1** education entry. Adding or removing entries is unobserved (the owner did neither).

| Section | Fields (`formField-…`) | Notes |
|---|---|---|
| Work Experience | `jobTitle` (text, req), `companyName` (text, req), `location` (text), `currentlyWorkHere` (checkbox), `startDate` "From" (date month/year, req), `roleDescription` (textarea) | Definition (#188): required `jobTitle, companyName, startDate`. `endDate` "To" exists (precision `YYYY-MM`) but is hidden while "I currently work here" is checked. Its DOM is unobserved. |
| Education | `schoolName` (**text**, req), `degree` (dropdown, req: High School / Associates / Bachelors / Masters / Doctorate / MBA, #200), `fieldOfStudy` (single-select prompt, optional, 338 values, #204), `gradeAverage` (text "Overall Result (GPA)") | **Education renders late.** At #194 the section shows a "Loading" skeleton. Fields appear at #201. Wait for `formField-schoolName`. From/To years are hidden on this tenant (#198). Owner-observed: **Degree was left empty by autofill (owner picked "Bachelors")**. **Field of Study was empty**: autofill searched the resume's wording and got `[]` (#193), and the owner searched "computer" and picked "Computer Science". |
| Languages | none until Add | unobserved |
| Skills | `skills` (multi-select prompt, label "Type to Add Skills", optional) | Autofill added 15 "(Suggested)" pills from `suggestedskills` (#190). The owner kept them. |
| Resume/CV | `formField-` (empty key), `attachments-FileUpload` with `input[file-upload-input-ref][multiple]` | Already holds the uploaded resume. |
| Websites | none until Add | unobserved |
| Social Network URLs | `linkedInAccount` (text, optional; label "If you would like us to view your LinkedIn profile, provide your profile URL (i.e. https://www.linkedin.com/in/YOURNAME).") | Owner-observed: the owner typed the LinkedIn URL here. Twitter/Facebook are hidden (#186). |

Save POSTs `workexperiences`, `educations`, `resumeattachments`, `socials`, `skills` and `PUT validate` (#225–#235).

## 7. Application Questions (`applyFlowPrimaryQuestionsPage`, #241 → #268)

- The container renders empty first (#241). Questions appear at #245 once the questionnaire JSON has loaded. Wait for a `[data-automation-id^="formField-"]` inside it.
- 9 tenant questions. Each wrapper is `formField-<questionId>`. Controls: `button[aria-haspopup=listbox][name=<questionId>][id="primaryQuestionnaire--<questionId>"]`, or `textarea#primaryQuestionnaire--<questionId>`.
- The listbox `aria-label` does **not** include the question text (`" Select One Required"`). Read the label from the `legend`.
- Option `li[data-value]` ids equal the JSON `possibleAnswers[].id` (#239 vs #247).

| Order | Question id (suffix) | Text (short) | Kind | Req | Options |
|---|---|---|---|---|---|
| a | …5a4c5a8c0000 | Have you ever worked at Expedia or any of its affiliates…? | dropdown | yes | Yes / No |
| b | …5a4c5a8c0003 | Subject to any non-competition / non-disclosure agreement…? | dropdown | no | Yes / No |
| c | …5ae631df0002 | Location preference if multiple locations | textarea | no | – |
| d | …5ae631df0003 | Open to relocation? (National / International) | dropdown | no | Nationally / Internationally / No |
| e | …5ae631df0007 | Willing to authorise background check processing? | dropdown | yes | Yes / No |
| f | …5ae631df000a | Minimum base salary or range expected | textarea | no | – |
| g | …5ae631df000b | Notice period if currently employed | textarea | no | – |
| h | …5ae631df000c | Eligible to work in the location you are applying to? | dropdown | yes | Yes / No |
| i | …5b7fcce20005 | Acknowledge not using AI during assessment ("Please enter "Yes" if you acknowledge") | dropdown | yes | Yes / No |

The full ids are `be9d22a83c52100160d1…`. Owner-observed: 9 tenant-specific questions mixing yes/no, choice and free text. The owner answered the optional ones too. Save is `POST .../questionnaireresponse?type=primary` with `{"questionnaireAnswers":[{"questionItem":{"id"},"questionMultipleChoiceAnswers":[{"id","descriptor"}]}|…]}` (#269).

**JSON source for this step:** `GET /wday/calypso/cxs/common/expedia/questionnaire/<questionnaireId>` (#239) returns `questions[]`. Each question has `id`, `body` (HTML), `order`, `required`, `type.descriptor` (`"Multiple Choice - Single Select"` / `"Text"`) and `possibleAnswers[] {id, answerText, order}`. `POST .../questionnaire/<id>/definition?type=primary` (#243) returns `required[]` and labels. The filler can read options from the DOM (open each listbox). The JSON has them without clicking.

## 8. Voluntary Disclosures (`applyFlowVoluntaryDisclosuresPage`, #279 → #289)

- Section "Personal Information (Completion is Voluntary)" with Expedia's instructional text (`instructionalText`).
  - `formField-gender`: dropdown, **optional**, options Female / Male / Undeclared (#280, #281).
- Section "Terms and Conditions", with text "By checking this box, I consent to my disclosed data being stored…".
  - `formField-acceptTermsAndAgreements`: checkbox `#termsAndConditions--acceptTermsAndAgreements`, label "I agree" with `abbr *`, `aria-required="true"`. **Required.**
- Owner-observed: Gender plus the required "I agree" consent checkbox. No ethnicity, veteran or disability questions on this tenant.
- Save: `PUT /wday/cxs/expedia/jobapplication/<appId>/termsandconditions` `{"acceptTermsAndAgreements":true}` and `PUT .../nonuspersonalinfo` `{"gender":{…}}` (#287, #288). `termsdata` (#126) carries the T&C HTML.
- The "T&C checkboxes" across the flow are two: `createAccountCheckbox` (account privacy, §2) and `acceptTermsAndAgreements` (this step). `phone-sms-opt-in` is optional and was left unchecked.

## 9. Review (`applyFlowReviewPage`, #306)

- **Review marker:** `[data-automation-id="applyFlowReviewPage"]`. Also the first h3 is "Review", the progress bar shows "current step 6 of 6 Review", and `pageFooterNextButton` text is **`Submit`**.
- Read-only. Each step has an `h3` (My Information, My Experience, Application Questions, Voluntary Disclosures). Values are in `span[id]` next to `label[for]`, or next to a rich-label div for questions. Empty values read `No Response`. Skills: `ul[data-automation-id="skills"]` plus a "MORE (10)" button.
- `POST .../selfidentify` fired here (#307) and returned only a disability-form definition. No disability step was shown.

## 10. Submit and success

- Clicking Submit sends `POST /wday/cxs/expedia/jobapplication/<appId>/finalize` with body `{}`, status 200, response `{"id": "<submitted id>", "person": {"id": …}}` (#310).
- The page then **navigates to Candidate Home**: a blank `#root` during load (#316), then #385.
- **Success marker:**
  - `[data-automation-id="CandidateHomePage"]` with modal `div[role="dialog"][data-automation-id="candidateHomeTaskModal"]`, whose `h2` is **"Application Submitted"**. The body says "Thank you for your application!" and "As a reminder, we limit applications to 5 within a 45-day window."
  - Close: `taskModalCloseButton`.
  - The applications table `table[data-automation-id="taskListContainer"] tr[data-automation-id="taskListRow"]` holds `applicationTitle` (job link), the requisition `R-111579`, `applicationStatus` "Application Received", and the date.
  - JSON: `GET /wday/cxs/expedia/search/applications?type=active` (#378) lists `{jobPostingAnchorId, jobRequisitionId, status:"Application Received", draft:false, dateApplied}`.
  - Use the finalize 200 response, or the modal h2, as the success marker.
- **Tenant cap (new finding):** Expedia limits a candidate to **5 applications per 45 days**. Behaviour past the cap is unobserved.

## 11. Already applied, CAPTCHA

- **Already-applied marker: unobserved.** Likely sources:
  - `GET /wday/calypso/cxs/candidatehome/expedia/search/applications?type=active&jobPostingAnchorId=Job_Posting_Anchor_ID=<jobPostingId>&draftsOnly=true`. It returned `{total:0}` before applying (#97, #122), but it only covers drafts.
  - `GET /wday/cxs/expedia/search/applications?type=active` after applying (#378).
  - `GET .../jobapplication/expedia/job/<jobPostingId>/canapplycontinue` → `{"canApply":true,"canContinue":true}` before applying (#121). The value after applying is unobserved.
- **CAPTCHA: none.** `noCaptchaWrapper` contained only the click filter and submit button (#105). The only bot defence seen is the `beecatcher` honeypot. No 429s or blocks in this single run.

## 12. `/wday/` JSON endpoints seen

Paths are under `https://<host>`. `<appId>` is the job-application id. `cxs` = `/wday/cxs/expedia`, `calypso` = `/wday/calypso/cxs`.

| Step | Endpoint | Purpose |
|---|---|---|
| job page | `GET cxs/search/job/<loc>/<jobPostingId>` (#38), `GET calypso/jobdetails/expedia/job/<jobPostingId>/info` (#95) | job detail: `jobReqId`, `includeResumeParsing`, `questionnaireId`, `canApply` |
| apply start | `GET calypso/jobapplication/expedia/jobpostings/<jobPostingId>/applyflowpages?applyDetail=autofillWithResume` (#98, #123) | step list (+ My Experience section visibility/required flags) |
| sign-up | `GET calypso/account/expedia/search/account/configuration` (#102) | password rules + consent label |
| sign-up | `GET calypso/account/expedia/search/authproviders?...` (#104) | `EMAIL_PASSWORD` only |
| after sign-in | `GET calypso/candidatehome/expedia/search/userprofile` (#118), `GET calypso/jobapplication/expedia/job/<jobPostingId>/canapplycontinue` (#121), `GET .../applications?...draftsOnly=true` (#122) | identity, can-apply, existing draft |
| autofill | `POST cxs/jobpostings/<jobPostingId>/jobapplications` (#125) | creates `<appId>` |
| autofill | `POST calypso/common/expedia/scanfile` (#132), `POST calypso/jobapplication/expedia/jobapplication/<appId>/resumeattachments` (#136) | virus scan, attach resume |
| My Information | `GET calypso/jobapplication/expedia/namedefinition?country=<id>` (#148), `addressdefinition?country=<id>` (#149) | **field definitions** (labels, required) |
| My Information | `POST .../jobapplication/<appId>/source` with `{}` (#154) | **definition** of source (required, `promptUrl`) |
| My Information | `GET .../values/sources/sources?jobApplication=<appId>` (#157), `GET .../values/phone/deviceTypes` (#158), `GET common/expedia/countries/<id>/countryphonecode` (#153), `GET common/expedia/countries` (#140) | **option lists** |
| My Information save | `POST .../source`, `/phonenumber`, `/name`, `/address`; `PUT .../package/<appId>/validate` (#172–#176) | save + validate |
| My Experience | `POST .../workexperiences` (#188), `/educations` (#198), `/socials` (#186), `/skills` (#192), `/resumeattachments` (#187) | definitions on load (schema with `required`, `hidden`), saves later (#226–#235) |
| My Experience | `GET .../values/educations/degrees?country=<id>` (#200), `GET .../values/educations/fieldsOfStudy[?search=]` (#204, #217), `GET .../schools?search=` (#191), `GET .../values/languages/languages` (#189), `POST .../search/jobapplication/suggestedskills` (#190) | option lists / lookups (the suggestedskills request body carries the parsed resume) |
| Questions | `GET calypso/common/expedia/questionnaire/<questionnaireId>` (#239), `POST .../questionnaire/<id>/definition?type=primary` (#243), `GET .../questionnaireanswers?type=primary` (#240) | **question definitions + options**, existing answers |
| Questions save | `POST .../questionnaireresponse?type=primary` (#269) | save answers |
| Disclosures | `GET .../values/personalInfo/gender?jobApplication=<appId>` (#280), `PUT cxs/jobapplication/<appId>/termsandconditions`, `PUT .../nonuspersonalinfo` (#274–#288) | options, save |
| Review | `POST .../selfidentify` (#307) | disability form definition (not shown) |
| Submit | `POST cxs/jobapplication/<appId>/finalize` (#310) | **submit** |
| Candidate Home | `GET cxs/search/applications?type=active` (#378) | submitted application list |
| every page | `POST .../package/<appId>/trackdropoff` | analytics ("Drop Off on My Information page…"), ignore |

## 13. Not observed (Task 6/7 must not assume these)

- Wrong-password message, forgot-password flow. The email Sign In form itself was seen on Haleon (§2a).
- Email verification (not required on Expedia; other tenants unknown).
- Apply Manually, Use My Last Application.
- Inline validation errors, and whether "Alerts" block Save and Continue.
- Standalone radio-button form fields; checkbox groups; number-type inputs (GPA is plain text).
- End date ("To") DOM; typing into the date spinbuttons (the owner never edited a date).
- Adding or deleting Work Experience, Education, Languages or Websites entries.
- Already-applied page or marker; the 5-per-45-days cap message.
- CAPTCHA; HTTP 429.
