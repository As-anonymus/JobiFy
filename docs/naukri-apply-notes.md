# Naukri apply flow: observed notes

Source: two manual applies recorded with `jobapp.portals.naukri.apply_recorder` on 2026-12-04.
Job A was an instant apply with no questions. Job B was a chatbot apply with three recruiter questions.
Both ended in "Applied to". Scrubbed copies of the captures are in `tests/fixtures/naukri/apply/`.
Anything not listed under "Observed" below has NOT been seen yet (see "Not observed").

## Observed

### Apply button (job page, logged in)
- Region: `div[class*="styles_jhc__apply-button-container"]` holds two buttons: `button.styles_save-job-button__*` ("Save") and the apply button.
- Apply button: `button#apply-button.apply-button`, text `Apply`. The `styles_apply-button__*` suffix is a hashed CSS-module class, so use `#apply-button`.
- Fixture: `job_header_apply_button.html`.
- The button looks identical for job A and job B. You cannot tell from the DOM before clicking whether questions will follow.

### What a click does
1. The page POSTs to `https://www.naukri.com/cloudgateway-workflow/workflow-services/apply-workflow/v1/apply`.
   - Request body (JSON) fields seen: `strJobsarr: [jobId]`, `logstr`, `flowtype: "show"`, `crossdomain`, `jquery`, `rdxMsgId`, `chatBotSDK: true`, `mandatory_skills`, `optional_skills`, `applyTypeId: "107"`, `closebtn: "y"`, `applySrc`, `sid: ""`, `mid: ""`.
   - Nothing in it is personal. The identity comes from the session cookies.
2. The response decides the path.

### Path A: instant apply (`apply_instant.json`)
- `body.statusCode == 0`.
- `body.jobs[0]` has `status: 200`, `message: "You have successfully applied to this job."`, `jobId`, `companyName`, `jobTitle`.
- `body.applyStatus` is `{ "<jobId>": 200 }`.
- `body.quotaDetails` has `dailyApplied`, `monthlyApplied`, `dailyQuota` (50) and `monthlyQuota` (2000).
- `skippableQuestions` is a list of question ids and was present even for the instant apply.
- `applyRedirectUrl` points at `/myapply/saveApply?...` and contains the user's `resId` and `id` (scrubbed in the fixture).
- There is no `chatbotResponse` and no `questionnaire`.
- The browser then navigates to the "Apply Confirmation" page (`<title>Apply Confirmation</title>`).

### Path B: chatbot apply (`apply_chatbot.json`)
- `body.statusCode == 0`. `body.jobs[0]` has NO `status`, `message` or `applyStatus` entry. Instead it has `questionnaire[]` and the response has a top-level `chatbotResponse`.
- `jobs[0].questionnaire[]` lists ALL questions up front. Each has:
  - `questionId` (string)
  - `questionName` (the text)
  - `questionType` (seen only `"Text Box"`)
  - `isMandatory`
  - `category` (e.g. `EXPERIENCE_IN_7681`)
  - `answerOption` (`{}` for text)
  - `answerOptionsMetadata`, `ddData`, `prefillData`, `dynamicQuesMetaData` (all null or empty here)
  - `questionnaireId`, `questionnaireType: "DEFAULT"`
- So questions can be read from JSON before touching the DOM.
- `chatbotResponse` is the first bot turn:
  - `speechResponse[]`: `{response, type:"text"}`. The first entry is a greeting that contains the owner's first and last name. The second is question 1.
  - `input`: `{type:"text", name:"Text", placeholder:""}`
  - `options: []`
  - `constraints: [{name:"max_length", value:100}]`
  - `controls: []`
  - `currentConversationName: "<jobId>_apply"`, `currentNodeName: "apply0"`, `currentNode: 0`
  - `isLeafNode: false`
  - `isApply: true`
  - `applyData: {"<jobId>": {"answers": {}}}`
  - `conversation_session_id`
  - `dataCommitted: false`

### Chatbot answers: `respond` endpoint
- Each answer is a POST to `https://www.naukri.com/cloudgateway-chatbot/chatbot-services/botapi/v5/respond`.
- Request body:
  ```
  {"input":{"text":["<ANSWER>"],"id":["-1"]},"appName":"<jobId>_apply","domain":"Naukri",
   "conversation":"<jobId>_apply","channel":"web","status":"Fresh","utmSource":"","utmContent":"","deviceType":"WEB"}
  ```
  The answer goes in `input.text[0]`. For free text, `input.id` is `["-1"]`. For options it is probably the option id (not observed).
- Response, per answer (`respond_q2.json`, `respond_q3.json`):
  - `speechResponse[0].response` is the next question text.
  - `input`, `options`, `constraints` and `controls` describe the next input. Here they were always text, `[]`, `max_length 100` and `[]`.
  - `currentNodeName` runs `apply1`, `apply2`, ... and `currentNode` is the index.
  - `isLeafNode: true` means this is the LAST question (it was true on the AWS question, which is the third). The answer to it still has to be sent.
  - `applyData.<jobId>.answers` maps `questionId` to the answers so far.
  - `isEditable`, `editResponse: "I made a mistake"`.
- Final response (`respond_done.json`, after the last answer):
  - `speechResponse[0].response == "Thank you for your responses."`
  - `actionType: [{action:"CLOSE", time:"2000"}, {action:"DISABLE_CHATBOX"}]`
  - `dataCommitted: true`
  - `isLeafNode: true`
  - `isApply: true`
  - `currentNodeName: "Thank you"` (the `currentConversationName` changes to `RecruiterQUP_educationDetails`, so don't rely on it).
  - `applyData` holds all answers.
- So the questions DO arrive through the `respond` API as well as the `apply` response. A later task can read the question, input type, options and constraints from JSON and send answers by DOM typing, or can watch the JSON while driving the DOM.
- No separate "apply" POST followed the last `respond`. The `respond` with `dataCommitted: true` plus the CLOSE action was the commit. The page then navigated to the confirmation page.

### Chatbot drawer DOM (fixtures `chatbot_drawer_*.html`)
- Container: `div.chatbot_Drawer.chatbot_right`. Its id is `_sj0n53812Drawer`, where the `_sj0n53812` prefix is a per-instance id, so match by class.
- Inside the drawer:
  - `.chatbot_DrawerContentWrapper`
  - `.chatbot_Nav` with the close `div.crossIcon`. Do not touch it. Closing it abandons the questionnaire.
  - `.chatbot_MessageContainer`, which holds `ul.list` (`id="chatList_<prefix>Messages"`)
  - the footer `.footerWrapper` with the input
  - the send control
  - `.chatbot_Overlay.show`, a full-page overlay that blocks the page behind
- Messages, as `li` elements inside the `ul`:
  - `li.botItem.chatbot_ListItem > .botMsg > div > span` is a bot line. The question text is in the span. The greeting comes first, then the questions.
  - `li.botItem.loader` shows the typing dots (`#typing`). It is present while the bot is "typing", so wait for it to go away before reading the last question.
  - `li.userItem.chatbot_ListItem > .userMsg > .chatbot_msgWrapper > span` is an answer already sent. The latest one has an `.editMsg` pencil, which is not to be clicked.
  - `li.botLogo` is just the logo.
- Text input: `div.textArea[contenteditable="true"]` (id `userInput_<prefix>InputBox`, placeholder "Type message here...") inside `.chatbot_InputContainer`. It is a contenteditable div, NOT an `<input>`. Type with keyboard events and Playwright's `fill()` may not fire the page's handlers (not verified).
- Send/save control: `div#sendMsg_<prefix>InputBox.send > div.sendMsg` with the text `Save` (not "Send"). It carries class `disabled` until the input has text (see drawer fixtures 1 and 2). It is wrapped in `#sendMsgbtn_container_<prefix>InputBox`.
- A hidden `<input type="file" class="chatbot_Uploader">` is in the drawer. Naukri never uploads a resume, so ignore it.
- Fixture drawer states:
  - 1 = loading
  - 2 = question 1 with the answer typed
  - 3 = question 2 asked (answer 1 shown)
  - 4 = question 3 asked
  - 5 = done ("Thank you for your responses.")
- Radio, checkbox and chip inputs were not seen, since all three questions were text. The JSON fields that will describe them are `input.type`, `options[]` and `questionType` (see "Not observed").

### Success markers
- DOM (both paths): the page becomes "Apply Confirmation" (`<title>Apply Confirmation</title>`). It has `div.acp-header-container` containing `.applied-job-content .job-title-text` with the text `Applied to "<Job title>"` (the title sits in `span.job-title`) and a `check_circle` image with `alt="success-icon"`.
- Fixtures: `applied_confirmation_instant.html`, `applied_confirmation_chatbot.html`.
- Path A JSON: `jobs[0].status == 200`, `applyStatus[jobId] == 200` and a success `message`.
- Path B JSON: the final `respond` has `dataCommitted == true`, `isApply == true` and the CLOSE action. The `apply` response alone does not mean success.
- Safest rule: treat it as success only when the confirmation page text `Applied to` appears (or path A's `applyStatus == 200`), and when the page URL or title is the "Apply Confirmation" page.

### Navigation after apply
- Both paths end up on `/myapply/saveApply?...` (the confirmation page). Job B navigated there about 2 s after "Thank you" (the CLOSE action's `time: "2000"`).

## Not observed (do NOT assume)
- **Already-applied state.** What the button shows on a job that was applied to earlier. Capture it before coding detection. The likely signals are the button text or the `applyStatus` code in the apply response.
- **Company-site (external) jobs.** The button text, `applyTypeId` and whether a popup or new tab opens. The plan says never auto-apply these, so detection has to be conservative: only act when `#apply-button` has exactly the text `Apply`.
- **Non-text question types** (radio, checkbox, chips, dropdown, `ddData`): their JSON and DOM are unknown.
- **Failure and error responses**: non-200 `jobs[0].status` values, the daily quota being exceeded, CAPTCHA or OTP challenges.
- **Skippable questions**: `skippableQuestions` ids were present, but how the UI lets you skip is unknown.
- Whether `fill()` works on the contenteditable input.
