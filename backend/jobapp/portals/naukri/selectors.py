"""Every Naukri apply-flow selector and text marker, in one place.

"Observed" entries come from the two recorded applies on 2026-12-04 (docs/naukri-apply-notes.md,
fixtures in tests/fixtures/naukri/apply/). "NOT observed" entries are conservative guesses for
states nobody has seen yet; they only ever stop an apply, never start one.
"""
import re

# --- Network (observed: apply_*.json, respond_*.json) ---
# POST on clicking Apply; its JSON decides instant apply vs chatbot.
APPLY_ENDPOINT = "/apply-workflow/v1/apply"
# POST per chatbot answer; its JSON is the next bot turn (or the final commit).
RESPOND_ENDPOINT = "/chatbot-services/botapi/v5/respond"
# GET while the job page loads; its URL carries the job id (also used by fetch_details).
JOB_DETAIL_ENDPOINT = "/jobapi/v4/job/"

# --- Job page header (observed: job_header_apply_button.html) ---
# The styles_apply-button__* class is a hashed CSS module, so match the id.
APPLY_BUTTON = "#apply-button"
# R10: proceed only when the apply button reads exactly this (trimmed). The comparison is
# case-insensitive because CSS text-transform can change what inner_text() returns.
APPLY_TEXT = "apply"

# --- Job page header, NOT observed (R10; synthetic fixtures *_synthetic.html) ---
# Already applied: the apply button, or a separate #already-applied marker, reading exactly "Applied".
# Strict on purpose: a false "applied" would drop a job without applying.
APPLIED_TEXT_RE = re.compile(r"^applied$", re.IGNORECASE)
ALREADY_APPLIED = "#already-applied"
# Company site: any header button whose text mentions the company site, or a company-site button.
COMPANY_SITE_TEXT_RE = re.compile(r"company\s*site", re.IGNORECASE)
COMPANY_SITE_BUTTON = "#company-site-button, [class*='company-site-button']"
# Header region holding the buttons (observed: styles_jhc__apply-button-container__*).
HEADER_BUTTONS = "div[class*='apply-button-container'] button"
# A logged-out page asks to log in or register instead of offering Apply.
LOGIN_TEXT_RE = re.compile(r"\blog\s*in\b|\blogin\b|\bregister\b", re.IGNORECASE)

# --- Challenges, NOT observed (spec 7.3: they stop the whole portal) ---
# Only VISIBLE matches count, and only real challenge widgets: reCAPTCHA / hCaptcha frames, captcha
# images and captcha forms. An invisible reCAPTCHA (size=invisible: its badge frame and hidden
# response textarea) and any other element whose id merely contains "captcha" sit on ordinary
# pages and must not stop the portal.
_NOT_INVISIBLE = ":not([src*='size=invisible'])"
CAPTCHA = ", ".join([
    f"iframe[src*='recaptcha' i]{_NOT_INVISIBLE}",
    f"iframe[src*='hcaptcha' i]{_NOT_INVISIBLE}",
    f"iframe[title*='captcha' i]{_NOT_INVISIBLE}",
    "img[src*='captcha' i]",
    "img[alt*='captcha' i]",
    "form[id*='captcha' i]",
    "form[action*='captcha' i]",
])
OTP_INPUT = "input[name*='otp' i], input[id*='otp' i], input[placeholder*='otp' i]"

# --- Chatbot drawer (observed: chatbot_drawer_*.html) ---
# The id prefix (_sj0n53812Drawer) is per instance, so match by class.
DRAWER = "div.chatbot_Drawer"
# Bot lines; the question text is in the span. The greeting comes first.
BOT_LINE = "ul.list > li.botItem.chatbot_ListItem:not(.loader)"
BOT_LINE_TEXT = ".botMsg span"
# Typing dots while the bot is "typing": wait for it to go before reading the question.
LOADER = "li.botItem.loader"
# Every message row (bot, user, logo), in order; the last one tells whose turn it is.
LIST_ITEM = "ul.list > li"
BOT_LOGO_CLASS = "botLogo"
USER_ITEM_CLASS = "userItem"
# questionnaire[].questionType of a free-text question (observed: apply_chatbot.json); only these are typed.
TEXT_QUESTION_TYPE = "Text Box"
# Text input: a contenteditable div, not an <input>.
TEXT_INPUT = "div.textArea[contenteditable='true']"
# Holds the text input; it gains d-none once the conversation is over (drawer 5).
INPUT_CONTAINER = ".chatbot_SendMessageContainer"
HIDDEN_CLASS = "d-none"
# The "Save" (send) control: div.send carries .disabled until the input has text.
SEND_ENABLED = "div.send:not(.disabled) > div.sendMsg"
# Cookie banner (live 2026-12-14): a dialog over the page that swallows clicks (the chatbot's Save) until
# dismissed. "Accept all" is the filled button; the other one is "Other options".
CONSENT_BANNER = "div.nI-cMp-consent-banner"
CONSENT_ACCEPT = "button.nI-cMp-consent-btn-filled"
# Never click these: the close icon abandons the questionnaire; the pencil edits a sent answer.
NEVER_CLICK = ".crossIcon, .chatbot_Nav, .editMsg"
# Message bubbles: option labels are never looked for inside these.
MESSAGE_BUBBLES = ".botMsg, .userMsg, .chatbot_Nav"
# Choice inputs, NOT observed (only text questions were seen): options are clicked by their exact
# visible label inside the drawer; a native dropdown is the one fallback.
DROPDOWN = "select"
DROPDOWN_OPTION = "option"

# --- Success (observed: applied_confirmation_*.html) ---
# The confirmation page's path; its query carries strJobsarr=[<jobId>] (observed applyRedirectUrl).
CONFIRMATION_PATH = "/myapply/saveApply"
# The confirmation page's <title>; recorded for reference, the text marker below is what is checked.
CONFIRMATION_TITLE = "Apply Confirmation"
CONFIRMATION_TEXT = ".acp-header-container .applied-job-content .job-title-text"
CONFIRMATION_MARKER = "Applied to"

# --- Applies page (observed 2026-12-13): loads page 1 of the owner's applies with a status trail per job.
APPLIES_URL = "https://www.naukri.com/myapply/historypage"
APPLIES_MARKER = "/applyapi/v5/history?"
APPLIES_EVERY_HOURS = 6

# --- Inbox invites (observed live 2026-12-05, docs/naukri-invites-notes.md) ---
INBOX_URL = "https://www.naukri.com/mnjuser/inbox"
# The inbox page POSTs this on load; its JSON lists the invites.
INVITES_MARKER = "ni-inboxusermails-svc-tmpl"
# Each invite is a card div[id="<mailId>"] (hex id) of this class; clicking it fills the details pane.
INVITE_CARDS = "div.inbox-company-card"
INVITE_APPLIED_TAG = ".apply.tag"
# The pane's own heading: what it is showing. Checked against the invite before anything is read or clicked.
INVITE_PANE_TITLE = "section.card-details-container .job-right-section .job-head-section span.title"
INVITE_PANE_COMPANY = "section.card-details-container .job-right-section .job-head-section span.company-name"
# The pane's Apply button (inside the pane); posts the same apply endpoint as job pages, then the same chatbot.
INVITE_APPLY_BUTTON = "section.card-details-container .action-panel button.apply-btn"

# --- Neo, Naukri's job agent (observed live 2026-12-11). Read only: its first answer lists jobs as JSON. ---
# Nothing on the page is clicked and nothing is typed; "Apply to all" is never used.
NEO_URL = "https://www.naukri.com/job-apply-agent?navBarVisibility=false"
NEO_MARKER = "/jobseeker-agent-aggregator-services/"
# The page first loads Neo's settings and history from the same service; only this reply can hold jobs.
NEO_ANSWER = "/agent-response"
NEO_MISSED_ACTION = "showMissedJobs"
NEO_MISSED_BUTTON = "Show missed jobs"  # the one thing the app ever presses on Neo's page
NEO_FOUND_VIA = "reco_neo"

# --- Recommended Jobs page (observed live 2026-12-10, docs/superpowers/specs/2026-12-10-naukri-recommended-jobs-design.md) ---
RECO_URL = "https://www.naukri.com/mnjuser/recommendedjobs"
# The page POSTs this on load (first tab) and on each tab click; the request body's "clusterId" names the tab.
RECO_MARKER = "/jobapi/v2/search/recom-jobs"
# The tab headers ("<Name> (<count>)"); the first is active on load. The only thing ever clicked on that page.
RECO_TAB = ".tab-list-item"
# Request clusterId -> found_via key. The first tab loads with clusterId null; any other id is "reco_other".
RECO_CLUSTERS: dict[str | None, str] = {
    None: "reco_apply",
    "apply": "reco_apply",
    "RecoCID_recommended": "reco_handpicked",
    "profile": "reco_profile",
    "preference": "reco_preference",
    "similar_jobs": "reco_similar",
}
RECO_OTHER = "reco_other"
