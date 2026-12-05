"""Workday apply-flow selectors, all observed in one recorded apply (Expedia, 2026-12-05).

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
# Opened popper (08_my_experience_field_of_study_search.html): associated with the container's id.
PROMPT_POPUP = '[data-automation-id="responsiveMonikerPrompt"][data-associated-widget={id}]'  # quoted id
PROMPT_BUSY_ATTR = "aria-busy"  # "true" while loading (#203)
PROMPT_TITLE = '[data-automation-id="promptTitle"]'  # "Search Results" after a server search (#218)
PROMPT_RESULTS_TITLE = "Search Results"
PROMPT_OPTION = '[data-automation-id="activeListContainer"] [data-automation-id="promptOption"]'
# Single vs multi is only visible on the opened popper (`data-automation-type="singleSelectPrompt"`);
# Skills was the only multi-select observed (§6), so it is told apart by key.
MULTI_PROMPT_KEYS = frozenset({"skills"})

# Text controls (§4 table "text"/"textarea"; 05, 07, 09). The listbox's label-less sibling input and the
# honeypot are excluded wherever these are used.
TEXTAREA = "textarea"  # Role Description, questionnaire Text questions (§4, 07, 09)
TEXT_CONTROL = ('textarea, input[type="text"], input[type="number"], input[type="email"], '
                'input[type="tel"], input[type="url"]')
CHECKBOX = 'input[type="checkbox"]'  # §4 table "checkbox"; state in .checked / aria-checked
SELECT_FILES_BUTTON = '[data-automation-id="select-files"]'  # carries the file field's id (07)

# Date (month/year), §4 table "date"; 07_my_experience.html. Typing into it is unobserved (§13).
DATE_WRAPPER = '[data-automation-id="dateInputWrapper"]'
DATE_DAY = '[data-automation-id="dateSectionDay-input"]'  # unobserved: only month/year was seen
DATE_MONTH = '[data-automation-id="dateSectionMonth-input"]'
DATE_YEAR = '[data-automation-id="dateSectionYear-input"]'

# File upload, §3 / §4 table "file"; 03, 07. fill_step never touches it.
FILE_INPUT = 'input[type="file"]'
FILE_ITEM_NAME = '[data-automation-id="file-upload-item-name"]'

# Honeypot on Create Account, §2 / 02_create_account.html: never filled.
HONEYPOT = '[data-automation-id="beecatcher"]'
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
