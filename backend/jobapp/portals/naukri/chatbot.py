"""Naukri recruiter chatbot: read each question (JSON first, DOM second), answer from the bank.

The JSON comes from the page's own apply and respond responses (docs/naukri-apply-notes.md);
the DOM is only used to type, pick options and press Save. Nothing is typed for a question the
answer bank cannot answer.
"""
from __future__ import annotations

import asyncio
import html
import random
import logging
import re
from dataclasses import dataclass, replace
from typing import Awaitable, Callable, Literal, Protocol
from urllib.parse import parse_qs, urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from rapidfuzz import fuzz

from jobapp.answers import FUZZY_MIN, AnswerBank, Question, norm
from jobapp.portals.base import ApplyResult
from jobapp.portals.naukri import selectors as S

ANSWER_DELAY_SECONDS = (0.8, 2.5)
TYPE_DELAY_MS = (40, 110)
TURN_TIMEOUT_MS = 20_000
CONFIRM_TIMEOUT_MS = 8_000
SAVE_TIMEOUT_MS = 5_000
ACTION_TIMEOUT_MS = 5_000  # every click, read and select in the drawer
CHOICE_SETTLE_MS = 1_000
POLL_SECONDS = 0.2
SUPPORTED_KINDS = frozenset({"text", "number", "choice", "multi"})

Delay = Callable[[], Awaitable[None]]
UNREADABLE_FINAL = "Naukri's final apply response could not be read"
Outcome = Literal["applied", "pending", "error"]


class ChatbotError(Exception):
    """The chatbot is in a state we will not act on; the message is the failure reason."""


class UnsupportedInput(ChatbotError):
    def __init__(self, question: str) -> None:
        super().__init__(f"Could not answer '{question}' (unsupported input)")


async def human_delay() -> None:
    await asyncio.sleep(random.uniform(*ANSWER_DELAY_SECONDS))


# --- JSON parsing ---

log = logging.getLogger(__name__)

def clean_text(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def _key(s: object) -> str:
    return re.sub(r"[^a-z]", "", str(s or "").lower())


_CHOICE_TYPES = {"radio", "radiobutton", "chip", "chips", "single", "singleselect", "select", "dropdown",
                 "list", "listmenu", "button", "buttons"}
_MULTI_TYPES = {"checkbox", "multi", "multiselect", "multichip", "multichips"}
_TEXT_TYPES = {"", "text", "textbox", "textarea"}
_NUMBER_TYPES = {"number", "numeric"}


def _option_label(o: object) -> str:
    if isinstance(o, dict):
        for k in ("label", "text", "value", "title", "name", "displayText"):
            if isinstance(o.get(k), (str, int, float)) and str(o[k]).strip():
                return clean_text(str(o[k]))
        return ""
    return clean_text(str(o)) if o is not None else ""


def _options(raw: object) -> tuple[str, ...]:
    items = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else ()
    return tuple(label for label in (_option_label(o) for o in items) if label)


def _loose_options(raw: object) -> tuple[str, ...]:
    """Options from fields never observed with data (`ddData`, `answerOptionsMetadata`): a list, a
    dict holding an options list, or a dict of plain labels. Anything else (metadata such as
    {"maxLength": 100}) gives no options, so a text question never turns into a choice."""
    if isinstance(raw, list):
        return _options(raw)
    if isinstance(raw, dict):
        for k in ("options", "values", "data", "list", "items"):
            if isinstance(raw.get(k), list):
                return _options(raw[k])
        if raw and all(isinstance(v, (str, dict)) for v in raw.values()):
            return _options(raw)
    return ()


def _kind(type_key: str, options: tuple[str, ...]) -> str:
    if type_key in _MULTI_TYPES:
        return "multi"
    if type_key in _CHOICE_TYPES or options:
        return "choice"
    if type_key in _TEXT_TYPES:
        return "text"
    if type_key in _NUMBER_TYPES:
        return "number"
    return type_key  # not observed: run_chatbot fails it as unsupported input


def question_from_turn(turn: dict) -> Question | None:
    """The question a bot turn asks, or None when it asks nothing (the conversation is over)."""
    if turn.get("dataCommitted"):
        return None
    lines = [clean_text(s.get("response", "")) for s in turn.get("speechResponse") or []
             if isinstance(s, dict) and s.get("type", "text") == "text"]
    lines = [line for line in lines if line]
    offered = _options(turn.get("options"))
    inp = turn.get("input")
    if not lines or (not inp and not offered):
        return None
    # An optional question offers a "Skip" chip beside the typing box: that chip is not an answer
    # choice, and a question whose only option is Skip is typed (seen live: "years of experience in RAG").
    options = tuple(o for o in offered if not _is_skip(o))
    type_key = _key(inp.get("type")) if isinstance(inp, dict) else ""
    return Question(lines[-1], _kind(type_key, options), options)


def _is_skip(label: str) -> bool:
    return _key(label) in ("skip", "skipthisquestion", "skipquestion")


def question_from_item(item: dict) -> Question:
    """A `questionnaire[]` entry from the apply response."""
    options = (_options(item.get("answerOption")) or _loose_options(item.get("ddData"))
               or _loose_options(item.get("answerOptionsMetadata")))
    return Question(clean_text(item.get("questionName", "")), _kind(_key(item.get("questionType")), options), options)


class ApplyTraffic:
    """Collects the page's apply and respond JSON for one job."""

    def __init__(self, job_id: str) -> None:
        self.job_id = str(job_id)
        self.apply_status: int | None = None
        self.apply_body: dict | None = None  # the latest READABLE apply body (the chatbot start, else a later one)
        self.apply_posts: list[tuple[int, bool]] = []  # per apply POST: (HTTP status, body was readable)
        self.http_errors: list[tuple[str, int]] = []
        self._turns: list[dict] = []
        self._respond_turns: list[dict] = []
        self.detail_urls: list[str] = []
        self._tasks: set[asyncio.Task] = set()

    # Playwright `page.on("response")` handler.
    def on_response(self, resp) -> None:
        url = resp.url
        if S.JOB_DETAIL_ENDPOINT in url:
            self.detail_urls.append(url)
            return
        kind = "apply" if S.APPLY_ENDPOINT in url else "respond" if S.RESPOND_ENDPOINT in url else None
        if kind is None or resp.request.method != "POST":
            return
        task = asyncio.ensure_future(self._read(kind, resp))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _read(self, kind: str, resp) -> None:
        try:
            body = await resp.json()
        except Exception:
            body = None
        self.record(kind, resp.status, body)

    def record(self, kind: str, status: int, body: object) -> None:
        if status >= 400:
            self.http_errors.append((kind, status))
        if kind == "apply":
            self.apply_status = status
            self.apply_posts.append((status, isinstance(body, dict)))
        if not isinstance(body, dict):
            return
        if kind == "apply":
            self.apply_body = body
            if isinstance(body.get("chatbotResponse"), dict):
                self._turns.append(body["chatbotResponse"])
        else:
            self._turns.append(body)
            self._respond_turns.append(body)

    def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()

    @property
    def turn_count(self) -> int:
        return len(self._turns)

    def latest_turn(self) -> dict | None:
        return self._turns[-1] if self._turns else None

    def _job(self) -> dict:
        """This job's entry in the apply response; {} when the response is about another job."""
        jobs = (self.apply_body or {}).get("jobs") or []
        return next((j for j in jobs if isinstance(j, dict) and str(j.get("jobId")) == self.job_id), {})

    def names_this_job(self) -> bool:
        return bool(self._job())

    def final_unreadable(self) -> bool:
        """The LATEST apply POST answered with a body we could not read (or not a JSON object)."""
        return bool(self.apply_posts) and not self.apply_posts[-1][1]

    def instant_applied(self) -> bool:
        if self.rejection() is not None or self.final_unreadable():
            return False
        body = self.apply_body or {}
        status = (body.get("applyStatus") or {}).get(self.job_id)
        return status == 200 or self._job().get("status") == 200

    def rejection(self) -> str | None:
        """Why Naukri rejected the LATEST apply response for this job, or None. A rejection is a
        per-job applyStatus other than 200 (seen live: 406 with a mandatory-field validationError) or a
        non-empty validationError; it overrides a committed chatbot or a confirmation page."""
        http = self.apply_posts[-1][0] if self.apply_posts else None
        body = self.apply_body or {}
        statuses = body.get("applyStatus")
        status = statuses.get(self.job_id) if isinstance(statuses, dict) else None
        errors = self._job().get("validationError")
        messages = [clean_text(str(e.get("message") or "")) for e in errors if isinstance(e, dict)] \
            if isinstance(errors, list) else []
        if http is not None and http >= 400 and http not in (401, 403):  # those are a login problem
            status = status if status not in (None, 200) else http
        elif status in (None, 200) and not errors:
            return None
        code = f" ({status})" if status not in (None, 200) else ""
        detail = "; ".join(m for m in dict.fromkeys(messages) if m)
        return f"Naukri rejected the application{code}" + (f": {detail}" if detail else "")

    def auth_failed(self) -> bool:
        """Any apply/respond answered 401/403: the session is gone, not the application rejected."""
        return any(s in (401, 403) for _, s in self.http_errors)

    def apply_failure(self) -> str | None:
        """A rejection, or a non-200 per-job status in the apply response (not observed), as a reason."""
        if (rejected := self.rejection()) is not None:
            return rejected
        job = self._job()
        status = job.get("status")
        if status is None or status == 200:
            return None
        message = clean_text(str(job.get("message") or ""))
        return f"Naukri apply returned status {status}" + (f": {message}" if message else "")

    def committed(self) -> bool:
        last = self._respond_turns[-1] if self._respond_turns else {}
        return (bool(last.get("dataCommitted")) and bool(last.get("isApply"))
                and self.job_id in (last.get("applyData") or {}))

    def questionnaire_type(self, text: str) -> str | None:
        """The raw `questionType` of this job's questionnaire entry for this question (best match,
        token-sort >= FUZZY_MIN, so slightly different bot wording still finds it), if any."""
        items = [i for i in self._job().get("questionnaire") or [] if isinstance(i, dict)]
        i = _best_index(text, [clean_text(i.get("questionName", "")) for i in items])
        return None if i is None else str(items[i].get("questionType") or "")

    def unanswered_questions(self) -> tuple[Question, ...]:
        items = self._job().get("questionnaire") or []
        answered: set[str] = set()
        turn = self.latest_turn() or {}
        for data in (turn.get("applyData") or {}).values():
            if isinstance(data, dict):
                answered.update(str(k) for k in (data.get("answers") or {}))
        # Shapes only (never question text or values), to check _will_ask against what the bot asks.
        log.info("naukri questionnaire: %s", [(str(i.get("questionType")), i.get("isMandatory"), bool(i.get("prefillData")),
                                                 bool(i.get("profileFieldName"))) for i in items if isinstance(i, dict)])
        return tuple(question_from_item(i) for i in items
                     if isinstance(i, dict) and str(i.get("questionId")) not in answered and _will_ask(i))


def _will_ask(item: dict) -> bool:
    """Whether the bot is likely to ask this questionnaire entry. Optional ones (isMandatory false)
    and ones Naukri fills from the profile (prefillData / profileFieldName, e.g. CTC) are often never
    asked (seen live: CTC listed but not asked), so they are not put to the owner up front; if the
    bot does ask one later, it comes back as its own question."""
    if item.get("isMandatory") is False:
        return False
    return not (item.get("prefillData") or item.get("profileFieldName"))


# --- Driving the chatbot ---

class ChatbotPage(Protocol):
    async def current_question(self) -> Question | None: ...

    async def answer(self, q: Question, value) -> None: ...

    async def outcome(self) -> Outcome: ...

    async def unanswered_questions(self) -> tuple[Question, ...]: ...


@dataclass(frozen=True)
class _Snapshot:
    loader: bool
    last_is_user: bool
    last_bot: str | None
    input_hidden: bool
    users: int


_SNAPSHOT_JS = """
(s) => {
  const drawers = document.querySelectorAll(s.drawer);
  const d = drawers[drawers.length - 1];
  if (!d) return null;
  const items = [...d.querySelectorAll(s.item)].filter(li => !li.classList.contains(s.logoClass));
  const last = items[items.length - 1];
  const bots = d.querySelectorAll(s.bot);
  const span = bots.length ? bots[bots.length - 1].querySelector(s.botText) : null;
  const box = d.querySelector(s.inputBox);
  return {
    loader: !!d.querySelector(s.loader),
    last_is_user: !!last && last.classList.contains(s.userClass),
    last_bot: span ? span.innerText : null,
    input_hidden: !box || box.classList.contains(s.hiddenClass),
    users: d.querySelectorAll('li.' + s.userClass).length,
  };
}
"""
_SNAPSHOT_ARGS = {
    "drawer": S.DRAWER, "item": S.LIST_ITEM, "logoClass": S.BOT_LOGO_CLASS, "bot": S.BOT_LINE,
    "botText": S.BOT_LINE_TEXT, "inputBox": S.INPUT_CONTAINER, "hiddenClass": S.HIDDEN_CLASS,
    "loader": S.LOADER, "userClass": S.USER_ITEM_CLASS,
}
_FORBIDDEN_JS = "(e, s) => !!e.closest(s)"


class PlaywrightChatbotPage:
    def __init__(self, page: Page, traffic: ApplyTraffic | None = None, *,
                 turn_timeout_ms: int = TURN_TIMEOUT_MS, confirm_timeout_ms: int = CONFIRM_TIMEOUT_MS) -> None:
        self._page = page
        self._traffic = traffic
        self._turn_timeout = turn_timeout_ms / 1000
        self._confirm_timeout = confirm_timeout_ms / 1000
        self._expected_turns: int | None = None  # the reply to our last answer is turn number N
        self._users_at_answer: int | None = None  # answer bubbles before our last answer

    @property
    def _drawer(self):
        return self._page.locator(S.DRAWER).last

    async def _snapshot(self) -> _Snapshot | None:
        try:
            data = await self._page.evaluate(_SNAPSHOT_JS, _SNAPSHOT_ARGS)
        except PlaywrightError:  # mid-navigation
            return None
        return _Snapshot(**data) if data else None

    async def confirmed(self) -> bool:
        """The "Applied to" confirmation is showing, and (when the job is known) for THIS job: the
        confirmation URL is /myapply/saveApply?strJobsarr=[<jobId>]... (observed applyRedirectUrl)."""
        try:
            marker = self._page.locator(S.CONFIRMATION_TEXT).filter(has_text=S.CONFIRMATION_MARKER)
            if await marker.count() == 0:
                return False
        except PlaywrightError:
            return False
        if self._traffic is None:
            return True
        return confirmation_names_job(self._page.url, self._traffic.job_id)

    def _replied(self, snap: _Snapshot) -> bool:
        """The bot has finished replying to our last answer (or we have not answered yet)."""
        if snap.loader or snap.last_is_user:
            return False
        if self._users_at_answer is not None and snap.users <= self._users_at_answer:
            return False
        t = self._traffic
        return t is None or self._expected_turns is None or t.turn_count >= self._expected_turns

    async def current_question(self) -> Question | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._turn_timeout
        reason = "No reply from the chatbot"
        while True:
            t = self._traffic
            if t is not None and t.committed():
                return None
            snap = await self._snapshot()
            if snap is not None and self._replied(snap):
                turn = t.latest_turn() if t is not None else None
                if turn is not None:
                    q = question_from_turn(turn)
                    if q is None:
                        return None
                    # Act only once the drawer shows the question the JSON asked.
                    if snap.last_bot is not None and norm(snap.last_bot) == norm(q.text):
                        return q
                    reason = f"Chatbot shows '{clean_text(snap.last_bot or '')}', expected '{q.text}'"
                elif snap.input_hidden:
                    return None
                elif snap.last_bot:
                    return Question(clean_text(snap.last_bot))
            if await self.confirmed():
                return None
            if loop.time() >= deadline:
                raise ChatbotError(reason)
            await asyncio.sleep(POLL_SECONDS)

    async def answer(self, q: Question, value) -> None:
        snap = await self._snapshot()
        if snap is None:
            raise ChatbotError("Chatbot drawer is gone")
        turns_before = self._traffic.turn_count if self._traffic is not None else None
        if q.kind in ("text", "number"):
            self._check_typeable(q)
            await self._type(q, str(value))
        elif q.kind in ("choice", "multi"):
            labels = value if isinstance(value, tuple) else (value,)
            for i, label in enumerate(labels):
                await self._click_option(q, str(label))
                if i < len(labels) - 1:
                    await asyncio.sleep(min(CHOICE_SETTLE_MS / 1000, self._turn_timeout))
                    after = await self._snapshot()
                    if after is None or after.users > snap.users:  # the first pick sent itself
                        raise UnsupportedInput(q.text)
            await self._save_if_needed(snap.users)
        else:
            raise UnsupportedInput(q.text)
        self._users_at_answer = snap.users
        self._expected_turns = None if turns_before is None else turns_before + 1

    def _check_typeable(self, q: Question) -> None:
        """Type only when questionnaire[] agrees this is a free-text question (or does not list it)."""
        qtype = self._traffic.questionnaire_type(q.text) if self._traffic is not None else None
        if qtype is not None and qtype.strip() != S.TEXT_QUESTION_TYPE:
            raise UnsupportedInput(q.text)

    async def _type(self, q: Question, value: str) -> None:
        box = self._drawer.locator(S.TEXT_INPUT)
        if await box.count() == 0 or not await box.first.is_visible():
            raise UnsupportedInput(q.text)
        box = box.first
        await box.click(timeout=ACTION_TIMEOUT_MS)
        await box.press_sequentially(value, delay=random.randint(*TYPE_DELAY_MS),
                                     timeout=ACTION_TIMEOUT_MS + len(value) * TYPE_DELAY_MS[1])
        if (await box.inner_text(timeout=ACTION_TIMEOUT_MS)).strip() != value.strip():
            raise ChatbotError(f"Typed answer did not appear for '{q.text}'")
        save = self._drawer.locator(S.SEND_ENABLED)
        try:
            await save.wait_for(state="visible", timeout=SAVE_TIMEOUT_MS)
        except PlaywrightError as e:
            raise ChatbotError(f"Save stayed disabled for '{q.text}'") from e
        await save.click(timeout=ACTION_TIMEOUT_MS)

    async def _click_option(self, q: Question, label: str) -> None:
        """Click the visible option whose label is exactly `label`, inside the drawer only."""
        found = self._drawer.get_by_text(label, exact=True)
        for i in reversed(range(await found.count())):
            el = found.nth(i)
            if not await el.is_visible():
                continue
            if await el.evaluate(_FORBIDDEN_JS, f"{S.MESSAGE_BUBBLES}, {S.NEVER_CLICK}"):
                continue
            await el.click(timeout=ACTION_TIMEOUT_MS)
            return
        selects = self._drawer.locator(S.DROPDOWN)
        for i in range(await selects.count()):
            sel = selects.nth(i)
            if await sel.is_visible() and label in [clean_text(t) for t in await sel.locator(S.DROPDOWN_OPTION).all_inner_texts()]:
                await sel.select_option(label=label, timeout=ACTION_TIMEOUT_MS)
                return
        raise UnsupportedInput(q.text)

    async def _save_if_needed(self, users_before: int) -> None:
        """A picked option may send itself; otherwise press Save once it is enabled (not observed)."""
        await asyncio.sleep(min(CHOICE_SETTLE_MS / 1000, self._turn_timeout))
        snap = await self._snapshot()
        if snap is not None and snap.users > users_before:
            return
        save = self._drawer.locator(S.SEND_ENABLED)
        if await save.count() and await save.first.is_visible():
            await save.first.click(timeout=ACTION_TIMEOUT_MS)

    async def outcome(self) -> Outcome:
        """Applied on the committed JSON or the confirmation page. Even after a JSON success, give
        the page (bounded) time to reach its own confirmation (/myapply/saveApply) before we close it."""
        t = self._traffic
        if t is not None and t.rejection() is not None:
            return "error"
        # A final apply response we could not read proves nothing: only the confirmation page then does.
        # The final POST can arrive while we wait, so this is re-evaluated at the deadline.
        def json_ok() -> bool:
            return t is not None and not t.final_unreadable() and t.rejection() is None \
                and (t.committed() or t.instant_applied())
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._confirm_timeout
        while not await self.confirmed():
            if t is not None and t.rejection() is not None:
                return "error"
            if loop.time() >= deadline:
                if json_ok():
                    return "applied"
                unreadable = t is not None and t.final_unreadable()
                # A committed chatbot whose final response was lost is an error; with nothing committed it is
                # still just pending (e.g. an instant apply whose body was lost to the navigation).
                failed = t is not None and (t.http_errors or t.rejection() is not None)
                return "error" if (unreadable and t.committed()) or failed else "pending"
            await asyncio.sleep(POLL_SECONDS)
        # A rejection can arrive while the confirmation page is already up: it still wins.
        return "error" if t is not None and t.rejection() is not None else "applied"

    def failure_reason(self) -> str | None:
        """Why outcome() said "error", when known."""
        t = self._traffic
        if t is None:
            return None
        return t.rejection() or (UNREADABLE_FINAL if t.final_unreadable() else None)

    async def unanswered_questions(self) -> tuple[Question, ...]:
        return self._traffic.unanswered_questions() if self._traffic is not None else ()


def _best_index(text: str, candidates: list[str]) -> int | None:
    """Index of the questionnaire text this bot line asks, by token-sort similarity >= FUZZY_MIN (the
    answer bank's scorer). Only the single best entry counts: sibling questions such as "...in SQL?"
    and "...in AWS ?" score about 91 against each other, so similarity never removes other entries."""
    key = norm(text)
    scored = [(fuzz.token_sort_ratio(key, norm(c)), -i) for i, c in enumerate(candidates) if norm(c)]
    if not scored:
        return None
    score, neg_i = max(scored)
    return -neg_i if score >= FUZZY_MIN else None


def _best_match(text: str, candidates: list[Question]) -> Question | None:
    i = _best_index(text, [c.text for c in candidates])
    return None if i is None else candidates[i]


def confirmation_names_job(url: str, job_id: str) -> bool:
    """True only on the confirmation (saveApply) page whose strJobsarr lists exactly this job id.
    strJobsarr is a bracket list, bare ([021226023317]) or JSON-quoted; ids are compared as strings
    so leading zeros and superstrings never match."""
    parsed = urlparse(url)
    if not parsed.path.rstrip("/").lower().endswith(S.CONFIRMATION_PATH.lower()):
        return False
    for raw in parse_qs(parsed.query).get("strJobsarr", []):
        ids = [p.strip().strip("\"'").strip() for p in raw.strip().strip("[]").split(",")]
        if job_id in ids:
            return True
    return False


def _known(bank: AnswerBank, p: Question) -> bool:
    """Whether the bank answers a question the bot has not asked yet. The questionnaire often lists a
    choice without its options (seen live for CTC); a saved answer then counts as known, and is
    mapped to the options the bot sends when it actually asks."""
    if bank.resolve(p) is not None:
        return True
    return p.kind in ("choice", "multi") and not p.options and bank.match(p) is not None


async def _questions_for_owner(cb: ChatbotPage, bank: AnswerBank, q: Question) -> tuple[Question, ...]:
    """The unknown question first (in the questionnaire's wording when it matches one), then every
    other unanswered question the bank cannot answer either."""
    pending = list(await cb.unanswered_questions())
    match = _best_match(q.text, pending)
    out = [replace(q, text=match.text) if match is not None else q]
    seen = {norm(q.text), norm(out[0].text)}
    for p in pending:
        k = norm(p.text)
        if p is match or not k or k in seen or _known(bank, p):
            continue
        seen.add(k)
        out.append(p)
    return tuple(out)


async def run_chatbot(cb: ChatbotPage, bank: AnswerBank, delay: Delay, max_questions: int = 25) -> ApplyResult:
    used: list[int] = []
    last_answered: str | None = None
    try:
        while True:
            q = await cb.current_question()
            if q is not None and last_answered is not None and norm(q.text) == last_answered:
                # Never resend: the same answer would most likely be rejected again.
                return ApplyResult("failed", reason=f"Chatbot re-asked '{q.text}' (answer rejected?)")
            if q is None:
                state = await cb.outcome()
                if state == "applied":
                    return ApplyResult("applied", used_entry_ids=tuple(used))
                rejected = getattr(cb, "failure_reason", lambda: None)() if state == "error" else None
                reason = (rejected or "Chatbot reported an error") if state == "error" \
                    else "Chatbot ended without a confirmation"
                return ApplyResult("failed", reason=reason)
            if len(used) >= max_questions:
                return ApplyResult("failed", reason="Too many questions")
            if q.kind not in SUPPORTED_KINDS:
                raise UnsupportedInput(q.text)
            resolved = bank.resolve(q)
            if resolved is None:
                questions = await _questions_for_owner(cb, bank, q)
                # An answer the bot cannot take (a date picker, an upload) would only fail after the
                # owner typed it, so fail now instead of asking.
                for p in questions:
                    if p.kind not in SUPPORTED_KINDS:
                        raise UnsupportedInput(p.text)
                return ApplyResult("needs_answer", questions=questions)
            await delay()
            await cb.answer(q, resolved.value)
            used.append(resolved.entry_id)
            last_answered = norm(q.text)
    except ChatbotError as e:
        return ApplyResult("failed", reason=str(e))
