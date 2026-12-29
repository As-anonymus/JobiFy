"""Workday apply-flow selectors, observed in one recorded apply (Expedia, 2026-12-05) unless marked.

Sources: docs/workday-apply-notes.md (section numbers below) and the scrubbed snapshots in
tests/fixtures/workday/apply/ (file names below). Anything marked "unobserved" is an assumption.
"""

# --- Page anatomy (notes §0; every snapshot 02-12) ---
APPLY_FLOW_ROOT = '[data-automation-id="applyFlowPage"]'
# The first one under main is the step title (12_review.html has one h3 per reviewed step after it).
STEP_TITLE = 'main h3[tabindex="-1"]'
# Step content containers, the most reliable step marker (§0: #129, #159, #194, #245, #279, #306).
STEP_CONTAINERS = (
    '[data-automation-id="applyFlowAutoFillPage"]',               # 03/04_autofill_resume_*.html
    '[data-automation-id="applyFlowMyInfoPage"]',                 # 05_my_information.html
    '[data-automation-id="applyFlowMyExpPage"]',                  # 07_my_experience.html
    '[data-automation-id="applyFlowPrimaryQuestionsPage"]',       # 09_application_questions.html
    '[data-automation-id="applyFlowVoluntaryDisclosuresPage"]',   # 11_voluntary_disclosures.html
    '[data-automation-id="applyFlowReviewPage"]',                 # 12_review.html
)
REVIEW_PAGE = '[data-automation-id="applyFlowReviewPage"]'  # §9, 12_review.html
LOADING_PAGE = '[data-automation-id="applyFlowLoadingPage"]'  # §0 (#141), between steps
# One button for Continue / Save and Continue / Submit (§0, 05/12 footers). fill_step NEVER clicks
# it, nor Back; they are listed here only so the caller (Task 7) and the tests share them.
NEXT_BUTTON = 'button[data-automation-id="pageFooterNextButton"]'
BACK_BUTTON = 'button[data-automation-id="pageFooterBackButton"]'

# --- Fields (notes §4) ---
# Wrapper `div[data-automation-id="formField-<key>"][data-fkit-id="<section>--<key>"]`; the fkit id is
# unique within one render (repeating sections carry an instance number, e.g. workExperience-185).
FORM_FIELD = '[data-automation-id^="formField-"]'
FORM_FIELD_PREFIX = "formField-"
FKIT_ATTR = "data-fkit-id"
# Labels: `label[for]` (standard), `fieldset > legend` (questionnaire rich text, date), §4 "Label association".
FIELD_LABEL = "label"
FIELD_LEGEND = "legend"
LABEL_FOR = 'label[for="{id}"]'  # {id}: the control's id, CSS-escaped by the caller
REQUIRED_MARK = "abbr"  # `<abbr>*</abbr>` in the label or legend, §4 "Required marking"
REQUIRED_SUFFIX = " Required"  # listbox buttons: aria-label ends with " Required" (§4)
REQUIRED_DESCENDANT = '[aria-required="true"]'  # inputs, textareas, checkboxes, prompt input (§4)
ARIA_LABELLED = "[aria-label]"  # listbox buttons carry " Required" in their aria-label (§4)
ANY_INPUT = "input"
# Never read or fill a control inside these (§4; R15 e).
HIDDEN_ANCESTOR = '[hidden], [aria-hidden="true"]'
# Section heading for a field: `div[role=group][aria-labelledby="<Section>-section"]` + `h4#<Section>-section`
# (§6, 05/07/11). Used to give a bare checkbox label ("I agree") its context ("Terms and Conditions").
SECTION_GROUP = '[role="group"][aria-labelledby$="-section"]'
# Instructions above a field in its section (11: "By checking this box, I consent to ..." above "I agree").
INSTRUCTIONAL_TEXT = '[data-automation-id="instructionalText"]'

# Dropdown (single choice), §4 table "dropdown"; 05_my_information.html, 06_..._listbox_open.html.
LISTBOX_BUTTON = 'button[aria-haspopup="listbox"]'
# A label-less `<input type="text" value="<optionId>">` follows every listbox button (§4): never a field.
# Options exist only after a click, in a popper appended at the end of body (06, 10 fixtures):
LISTBOX_BY_ID = 'ul[role="listbox"][id={id}]'  # {id}: the button's aria-controls (a quoted CSS string)
LISTBOX_OPTION = 'li[role="option"]'  # placeholder "Select One" has data-value="" aria-disabled="true"

# Searchable prompt (Country Phone Code, Field of Study: single; Skills: multi), §4 table; 05, 07, 08.
PROMPT_CONTAINER = '[data-automation-id="multiSelectContainer"]'
PROMPT_INPUT = 'input[placeholder="Search"]'  # no type attribute; its value is the search text
PROMPT_PILL = '[data-automation-id="selectedItemList"] [data-automation-id="promptOption"]'  # data-automation-label
# Round 5 (Haleon DOM, 2026-12-06): a pill is `selectedItem` (aria-label "<label>, press delete to clear
# value.") holding a `DELETE_charm` and the `promptOption`. Haleon's source prompt picks a unique search hit
# on Enter by itself (no "Search Results" list).
PROMPT_SELECTED_ITEM = '[data-automation-id="selectedItemList"] [data-automation-id="selectedItem"]'
PROMPT_DELETE = '[data-automation-id="DELETE_charm"]'
PROMPT_OPTION_ANY = '[data-automation-id="promptOption"]'
# Opened popper (08_my_experience_field_of_study_search.html): associated with the container's id.
PROMPT_POPUP = '[data-automation-id="responsiveMonikerPrompt"][data-associated-widget={id}]'  # quoted id
PROMPT_BUSY_ATTR = "aria-busy"  # "true" while loading (#203)
PROMPT_TITLE = '[data-automation-id="promptTitle"]'  # "Search Results" after a server search (#218)
PROMPT_RESULTS_TITLE = "Search Results"
PROMPT_NO_MATCH_TITLE = "No matches found"  # live TIAA: the whole list follows it, only the rows in view in the page
PROMPT_LIST = '[data-automation-id="activeListContainer"]'
PROMPT_OPTION = '[data-automation-id="activeListContainer"] [data-automation-id="promptOption"]'
# Single vs multi is only visible on the opened popper (`data-automation-type="singleSelectPrompt"`);
# Skills was the only multi-select observed (§6), so it is told apart by key.
MULTI_PROMPT_KEYS = frozenset({"skills"})

# Text controls (§4 table "text"/"textarea"; 05, 07, 09). The listbox's label-less sibling input and the
# honeypot are excluded wherever these are used.
TEXTAREA = "textarea"  # Role Description, questionnaire Text questions (§4, 07, 09)
TEXT_CONTROL = ('textarea, input[type="text"], input[type="number"], input[type="email"], '
                'input[type="tel"], input[type="url"]')
# Radio groups: UNOBSERVED DOM. Haleon's My Information showed "Have you worked for Haleon in the past?"
# with Yes / No radios (round 3, screenshot only). Read as one choice; the group label is its legend,
# its aria-labelledby, or the field's label that belongs to no radio.
RADIO = 'input[type="radio"], [role="radio"]'
RADIO_GROUP = '[role="radiogroup"], fieldset'
CHECKBOX = 'input[type="checkbox"]'  # §4 table "checkbox"; state in .checked / aria-checked
SELECT_FILES_BUTTON = '[data-automation-id="select-files"]'  # carries the file field's id (07)

# Date (month/year), §4 table "date"; 07_my_experience.html. Typing into it is unobserved (§13).
DATE_WRAPPER = '[data-automation-id="dateInputWrapper"]'
DATE_DAY = '[data-automation-id="dateSectionDay-input"]'  # unobserved: only month/year was seen
DATE_MONTH = '[data-automation-id="dateSectionMonth-input"]'
DATE_YEAR = '[data-automation-id="dateSectionYear-input"]'
# Haleon My Experience, 2026-12-08 (fixture 18): each section is a React-controlled spinbutton covered by its
# "MM"/"YYYY" display div; fill() is ignored, only keyboard digits typed while it has focus count. The
# sections appear in document order (MM/YYYY here); ArrowRight moves between them (the field's help text).
DATE_SECTION_INPUT = '[data-automation-id^="dateSection"][data-automation-id$="-input"]'
DATE_SECTION_DISPLAY = '[data-automation-id="dateSection{part}-display"]'  # part: Day / Month / Year

# File upload, §3 / §4 table "file"; 03, 07, 19.
FILE_INPUT = 'input[type="file"]'
# Round 9 (Haleon Resume/CV, fixture 19): a file field's own input (`multiple`); fill_step puts the resume
# on it only when the field is a required, empty Resume/CV field.
FILE_UPLOAD_INPUT = 'input[data-automation-id="file-upload-input-ref"]'
# Round 10 (Haleon, 2026-12-08 DOM): an attached file's item shows its name at once, but stays uploading
# while it holds `file-loading-dots` and its live message reads "<name> loading"; Next then is refused.
FILE_UPLOAD_ITEM = '[data-automation-id="file-upload-item"]'
FILE_LOADING_DOTS = '[data-automation-id="file-loading-dots"]'
FILE_LIVE_MESSAGE = '[data-automation-id="ariaLiveMessage"]'
FILE_LOADING_RE = r"\bloading\b"
# unobserved: an upload error on the item
FILE_ITEM_ERROR = '[data-automation-id="errorMessage"], [data-automation-id="inputAlert"]'
FILE_ITEM_NAME = '[data-automation-id="file-upload-item-name"]'

# Honeypot on Create Account, §2 / 02_create_account.html: never filled.
HONEYPOT = '[data-automation-id="beecatcher"]'
# Controls a step container shows: when read_step finds no fields but these exist, the reader missed them
# (round 3, Haleon). Footer buttons are plain buttons and do not count.
STEP_CONTROLS = ('input:not([type="hidden"]):not([type="file"]), textarea, select, '
                 'button[aria-haspopup="listbox"], [role="radio"], [role="checkbox"], [role="combobox"]')
# Create Account password fields (§2, 02): never read as step fields; the caller signs in.
PASSWORD_INPUT = 'input[type="password"]'
HONEYPOT_ID = "beecatcher"
# The same honeypot without its automation id: name="website" and the label "Enter website. This input
# is for robots only, do not enter if you're human." (§2, 02_create_account.html).
HONEYPOT_NAME = "website"
HONEYPOT_LABEL_TEXT = "for robots only"

# Late-rendering content (§6 Education skeleton #194 → #201, §7 empty questions container #241 → #245).
MY_EXPERIENCE_PAGE = '[data-automation-id="applyFlowMyExpPage"]'
EDUCATION_SECTION = '[role="group"][aria-labelledby="Education-section"]'
ADD_BUTTON = 'button[data-automation-id="add-button"]'  # "Add" when a section is empty (§6)
QUESTIONS_PAGE = '[data-automation-id="applyFlowPrimaryQuestionsPage"]'

# --- Apply flow around the steps (Task 7) ---
# Job page (notes §1; 01_job_start_application_popup.html).
JOB_HEADER = '[data-automation-id="jobPostingHeader"]'  # its parent holds only the title and the Apply area
JOB_DESCRIPTION = '[data-automation-id="jobPostingDescription"]'  # never scanned for markers (free text)
REQUISITION_ID = '[data-automation-id="requisitionId"] dd'  # "R-111579"; the URL slug ends "_R-111579-1"
APPLY_BUTTON = 'a[data-automation-id="adventureButton"]'  # text "Apply", role=button (#41)
# A job with a saved draft (Cisco, 2026-12-08; 17_job_continue_application.html): instead of Apply, the
# job posting shows `a[role=button][data-automation-id="continueButton"]` "Continue Application" whose href
# is the job URL + "/apply". Looked for only inside the job posting; Apply wins when both show.
CONTINUE_APPLICATION_BUTTON = '[data-automation-id="jobPostingPage"] a[data-automation-id="continueButton"]'
# "Continue / Start Over" choice when resuming a draft: UNOBSERVED. Recognised only as a dialog with a
# button or link whose whole text is "Continue" or "Continue Application" (and no Autofill link, so not
# the Start Your Application popup); only that button is ever clicked, never "Start Over" / delete.
DIALOG = '[role="dialog"], [role="alertdialog"]'
DIALOG_ACTION = 'button, a[role="button"], [role="button"]'
RESUME_CONTINUE_RE = r"^continue( application)?$"
# Round 7 (review): Continue is clicked only after Continue Application, and only when the dialog reads as
# being about the saved application: it mentions one, or offers to start over / start new.
RESUME_DIALOG_TEXT_RE = (r"\b(saved|in[ -]progress|draft|unfinished|incomplete|left off)\b"
                         r"|\bresume your application\b|\bcontinue (your|where)\b")
START_OVER_RE = r"^start (over|new|a new application|again)$"
# Files a step shows as attached (04 Autofill, 07 My Experience "Resume/CV", 12 Review): each name must be
# the owner's resume (round 7: a resumed draft may carry another file).
FILE_NAME = '[data-automation-id="file-upload-item-name"]'
# "Start Your Application" popup (§1, #42) and its mode links.
START_POPUP = '[data-automation-id="wd-popup-frame"][role="dialog"]'
AUTOFILL_LINK = 'a[data-automation-id="autofillWithResume"]'
# Already-applied marker: UNOBSERVED (§11, §13). Best-effort text match inside JOB_HEADER's parent only,
# and only when no enabled Apply button shows (R24); the regex lives in apply_page.py.

# Create Account / Sign In (§2; 02_create_account.html, Expedia). Haleon (gsknch, recorded 2026-12-05):
# 14_sign_in_chooser.html (#105) and 15_sign_in_email.html (#106); its Create Account (#107-#126) matched
# 02 except that it had no privacy checkbox.
SIGN_IN_CONTENT = '[data-automation-id="signInContent"]'
AUTH_TITLE = "#authViewTitle"  # h3 "Create Account" (02) / h3 "Sign In" (15); h2 "Sign In" on the chooser (14)
# Sign-in chooser (14): Apple / Google / LinkedIn buttons, "OR", then "Sign in with email". Only the
# email button is ever clicked; the social / SSO buttons below are listed so tests can prove that.
EMAIL_SIGN_IN = 'button[data-automation-id="SignInWithEmailButton"]'
SOCIAL_SIGN_IN = ('[data-automation-id="AppleSignInButton"], [data-automation-id="GoogleSignInButton"], '
                  '[data-automation-id="LinkedInSignInButton"]')  # NEVER clicked
AUTH_EMAIL = 'input[data-automation-id="email"]'
AUTH_PASSWORD = 'input[data-automation-id="password"]'
AUTH_VERIFY_PASSWORD = 'input[data-automation-id="verifyPassword"]'  # only on Create Account
CREATE_ACCOUNT_CHECKBOX = 'input[data-automation-id="createAccountCheckbox"]'
CREATE_ACCOUNT_CHECKBOX_ID = "createAccountCheckbox"
# The privacy notice above the consent box (02: richText inside the expandable notice), not the
# password rules (`passwordRulesList` also holds a richText).
PASSWORD_RULES = '[data-automation-id="passwordRulesList"]'
RICH_TEXT = '[data-automation-id="richText"]'
# Create Account submits by clicking the overlay; the real `createAccountSubmitButton` is
# tabindex=-2 aria-hidden under it and is never clicked (§2, 02).
CREATE_ACCOUNT_SUBMIT = '[data-automation-id="click_filter"][aria-label="Create Account"]'
# Sign In submit (15): the same pattern as Create Account. The overlay
# `click_filter[aria-label="Submit"]` inside `noCaptchaWrapper` is clicked; the real
# `signInSubmitButton` ("Sign In") is tabindex=-2 aria-hidden under it and is never clicked.
SIGN_IN_SUBMIT = '[data-automation-id="noCaptchaWrapper"] [data-automation-id="click_filter"]'
SIGN_IN_LINK = 'button[data-automation-id="signInLink"]'  # "Already have an account? Sign In" (02, Haleon #107)
CREATE_ACCOUNT_LINK = 'button[data-automation-id="createAccountLink"]'  # "Don't have an account yet?" (15)
SIGNED_IN_MENU = '[data-automation-id="utilityButtonAccountTasksMenu"]'  # §2, signed-in header (03-12)

# Autofill with Resume (§3; 03/04_autofill_resume_*.html).
AUTOFILL_PAGE_ID = "applyFlowAutoFillPage"
RESUME_UPLOAD = '[data-automation-id="resumeUpload"]'
RESUME_FILE_INPUT = '[data-automation-id="resumeUpload"] input[data-automation-id="file-upload-input-ref"]'
UPLOAD_NAME = '[data-automation-id="resumeUpload"] [data-automation-id="file-upload-item-name"]'  # (04)
UPLOAD_DONE = '[data-automation-id="resumeUpload"] [data-automation-id="file-upload-successful"]'  # (#133)

# Steps: any `applyFlow<Name>Page` under the flow root is a step container (§0 lists the six seen);
# the root and the loading overlay share the prefix and are excluded.
STEP_CONTAINER_ANY = '[data-automation-id^="applyFlow"][data-automation-id$="Page"]'
NOT_STEP_CONTAINERS = ("applyFlowPage", "applyFlowLoadingPage")
REVIEW_PAGE_ID = "applyFlowReviewPage"
REVIEW_TITLE = "Review"  # the first h3 on the Review step (§9)
SUBMIT_TEXT = "Submit"  # pageFooterNextButton's text on Review only (§0, §9)

# Errors: UNOBSERVED (§4 "Inline errors are unobserved", §13). Assumed from Workday's naming next to
# the observed alerts (`alertHeading` / `inputAlert`, 05): `errorHeading` / `inputError`, plus the
# common `errorMessage` / `errorBanner`. `[role="alert"]` is NOT an error: Workday uses it for
# "page is loaded" and "successfully uploaded" (01, 04, 07, 12).
ERROR_TEXT = ('[data-automation-id="errorMessage"], [data-automation-id="errorBanner"], '
              '[data-automation-id="errorHeading"], [data-automation-id="inputError"]')
ERROR_ITEM = '[data-automation-id="errorHeading"] li button[aria-describedby]'  # observed: Walmart, 2026-12-23
INVALID_FIELD = '[aria-invalid="true"]'  # observed as true on a refused dropdown (Walmart, 2026-12-23)
# Where a tenant limit or page-level message may show (dialogs observed: 01 popup, 13 modal).
MESSAGE_CONTAINERS = '[role="dialog"], [role="alert"], [role="alertdialog"]'

# CAPTCHA: none observed (§11, `noCaptchaWrapper` held only the click filter). Common widget frames.
CAPTCHA = ('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="captcha"], '
           'iframe[src*="arkoselabs"], iframe[title*="captcha" i], .g-recaptcha, .h-captcha')

# Success (§10; 13_success_candidate_home.html).
CANDIDATE_HOME = '[data-automation-id="CandidateHomePage"]'
SUCCESS_MODAL_HEADING = '[data-automation-id="candidateHomeTaskModal"] h2'  # "Application Submitted"
FINALIZE_PATH_SUFFIX = "/finalize"  # POST .../jobapplication/<appId>/finalize → 200 (#310)

# Plain-text headings a click "outside" may land on to close a list that ignores Escape (live Verizon
# 2026-12-14): the step title (h3) and section titles (h4), then the job title (h2). Never links or buttons.
OUTSIDE_CLICK_TARGETS = 'h3[tabindex="-1"], h4[id$="-section"], h2[data-automation-id="jobTitleHeading"]'
