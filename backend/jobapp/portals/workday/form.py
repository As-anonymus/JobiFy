"""Workday step engine: read one apply-flow step, fill it from the owner's answer bank.

`read_step` reads the fields of the step on screen (docs/workday-apply-notes.md §4). `fill_step`
decides every field first and collects every unknown; when anything is unknown or unsupported it
fills nothing. It never clicks Next / Save and Continue / Submit (one `pageFooterNextButton`): the
caller decides.

What gets filled (the brief, amended by the owner's rulings):
- Required fields whose value is empty, from the bank. Autofill values are kept, except:
- R15 (a) First / Last name are always set from the bank when it has them (autofill used ALL CAPS).
- R15 (b) Address line 1 / City / State / Postal code are set from the bank when it has them;
  otherwise an optional one autofill filled is cleared (it put the resume heading there).
- R15 (c) Phone number is typed as national digits only; Country Phone Code is chosen in its own
  widget, Phone Device Type from the bank.
- R15 (d) Optional fields are filled only when the bank has an answer AND the field is LinkedIn,
  Degree, Field of study or How did you hear about us. Every other optional field is left alone.
- R15 (e) Hidden inputs, the `beecatcher` honeypot and the file input are never touched.
- R17 Consent / terms / acknowledgement / privacy items are answered only from a bank entry whose
  label or alias IS the item's full wording; they are asked once per wording otherwise.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal, NamedTuple, Protocol, runtime_checkable

from playwright.async_api import Error as PlaywrightError

from jobapp.answers import AnswerBank, Question, Resolved, norm
from jobapp.models import AnswerEntry
from jobapp.portals.naukri.chatbot import ACTION_TIMEOUT_MS, POLL_SECONDS, TYPE_DELAY_MS, Delay
from jobapp.portals.workday import selectors as S

Kind = Literal["text", "number", "choice", "multi", "checkbox", "date", "file"]

LISTBOX_TIMEOUT_S = 5.0  # options appear after the click (§4)
PROMPT_TIMEOUT_S = 8.0  # server search results (§4, #217 → #218)
LATE_CONTENT_TIMEOUT_S = 15.0  # Education skeleton, empty questions container (§6, §7)
CLOSE_TIMEOUT_S = 2.0
YES_NO = ("Yes", "No")


@dataclass(frozen=True)
class FieldView:
    automation_id: str  # the wrapper's data-fkit-id (unique within the render), else its formField key
    label: str
    kind: Kind
    options: tuple[str, ...]  # dropdown options; () for searchable prompts (only a search lists them)
    required: bool
    value: str  # "" when empty; checkbox "true" when ticked; prompt: selected pills joined by ", "


@dataclass(frozen=True)
class StepView:
    title: str
    fields: tuple[FieldView, ...]
    is_review: bool


class FillOutcome(NamedTuple):
    filled: tuple[int, ...]  # answer-bank entry ids used
    unknown: tuple[Question, ...]  # for the owner; nothing was filled when this is non-empty
    unsupported: str | None  # why the step cannot be filled; nothing was filled (or the fill broke off)


class FillError(Exception):
    """A DOM action did not take effect; the message is the reason for the caller."""


# --- Which bank question a field is ---

# Standard field keys (§5, §6) → the seeded bank entry's label, so answers land in the seeds.
BANK_QUESTION = {
    "legalName--firstName": "First name",
    "legalName--lastName": "Last name",
    "phoneNumber": "Phone number",
    "phoneType": "Phone device type",
    "countryPhoneCode": "Country phone code",
    "addressLine1": "Address line 1",
    "city": "City",
    "postalCode": "Postal code",
    "country": "Country",
    "source": "How did you hear about us",
    "degree": "Degree",
    "fieldOfStudy": "Field of study",
    "linkedInAccount": "LinkedIn URL",
}
NAME_KEYS = frozenset({"legalName--firstName", "legalName--lastName"})
PHONE_KEY = "phoneNumber"
COUNTRY_CODE_KEY = "countryPhoneCode"
DEVICE_TYPE_KEY = "phoneType"
ADDRESS_SECTION = "address"
ADDRESS_KEYS = frozenset({"addressLine1", "city", "postalCode"})  # §5; State was not on the India form
STATE_LABELS = frozenset({"state", "state province", "province"})
OPTIONAL_FILL_KEYS = frozenset({"linkedInAccount", "degree", "fieldOfStudy", "source"})  # R15 (d)
# R17: consent-like wording is answered only from an exact saved answer (plus Gender, a disclosure).
_EXACT_ONLY = re.compile(
    r"\b(agree\w*|consent\w*|acknowledg\w*|terms?|conditions?|privacy|authori[sz]\w*|accept\w*|gender)\b", re.I)


def field_key(f: FieldView) -> str:
    return f.automation_id.split("--", 1)[1] if "--" in f.automation_id else f.automation_id


def _section(f: FieldView) -> str:
    return re.sub(r"-\d+$", "", f.automation_id.split("--", 1)[0]) if "--" in f.automation_id else ""


def question_text(f: FieldView) -> str:
    return BANK_QUESTION.get(field_key(f)) or f.label


def _exact_only(f: FieldView, text: str) -> bool:
    return f.kind == "checkbox" or bool(_EXACT_ONLY.search(text))


def _is_address(f: FieldView) -> bool:
    return _section(f) == ADDRESS_SECTION and (field_key(f) in ADDRESS_KEYS or norm(f.label) in STATE_LABELS)


def _ask(f: FieldView, text: str) -> Question:
    if f.kind == "checkbox":
        return Question(text, "choice", YES_NO)
    if f.kind in ("choice", "multi"):
        return Question(text, f.kind, f.options) if f.options else Question(text, "text")
    return Question(text, f.kind if f.kind == "number" else "text")


def _saved(bank: AnswerBank, text: str, exact: bool) -> AnswerEntry | None:
    """The bank entry with a non-blank answer for this question (raw answer wanted), if any."""
    q = Question(text)
    hit = bank.match_exact(q, include_blank=True) if exact else bank.match(q, include_blank=True)
    return hit if hit is not None and (hit.answer or "").strip() else None


def _resolve(bank: AnswerBank, q: Question, exact: bool) -> Resolved | None:
    r = bank.resolve(q, exact_only=exact)
    if r is None and q.kind == "text":  # e.g. a choice-kind seed ("State") answering a text input
        e = _saved(bank, q.text, exact)
        return Resolved(e.id, e.answer.strip()) if e else None
    return r


# --- Phone numbers and dates ---

def national_number(raw: str, country_codes) -> str | None:
    """National digits of a phone number (R15 c): drop a leading +<code> / 00<code> (only a known
    code), one trunk 0, spaces, dashes, dots and parentheses. None when it cannot be done safely."""
    s = (raw or "").strip()
    if not s:
        return ""
    if re.search(r"[^\d\s+\-().]", s):
        return None
    digits = re.sub(r"\D", "", s)
    intl = re.match(r"^\(?\s*(\+|00)", s)
    if intl:
        if intl.group(1) == "00":
            digits = digits[2:]
        code = next((c for c in sorted(set(country_codes), key=len, reverse=True) if c and digits.startswith(c)), None)
        if code is None:
            return None
        digits = digits[len(code):]
    if digits.startswith("0"):
        digits = digits[1:]
    return digits or None


def _code_digits(s: str) -> str:
    m = re.search(r"\+\s*(\d+)", s or "")
    return m.group(1) if m else "".join(re.findall(r"\d", s or ""))


def _same_code(answer: str, value: str) -> bool:
    a, v = _code_digits(answer), _code_digits(value)
    if a:
        return a == v
    return bool(norm(answer)) and f" {norm(answer)} " in f" {norm(value)} "


def _pick_code(answer: str, options: tuple[str, ...]) -> str | None:
    """A bare code ("+91") picks the one option carrying it ("India (+91)"); ambiguous codes do not."""
    a = _code_digits(answer)
    hits = [o for o in options if a and _code_digits(o) == a]
    return hits[0] if len(hits) == 1 else None


def parse_date(raw: str) -> tuple[int, int, int] | None:
    """(day, month, year) from DD/MM/YYYY or YYYY-MM-DD; None for anything else or an invalid date."""
    s = (raw or "").strip()
    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s):
        d, mo, y = (int(x) for x in m.groups())
    elif m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        y, mo, d = (int(x) for x in m.groups())
    else:
        return None
    try:
        date(y, mo, d)
    except ValueError:
        return None
    return d, mo, y


# --- Deciding (pure) ---

@dataclass(frozen=True)
class _Action:
    field: FieldView
    op: Literal["type", "clear", "choose", "prompt", "check", "date"]
    value: str = ""  # text to type, option to choose, or the prompt's search text
    entry_id: int | None = None
    label: str = ""  # prompt: the option to pick, known after the search
    day_month_year: tuple[int, int, int] | None = None


class _Unknown(NamedTuple):
    question: Question


class _Unsupported(NamedTuple):
    reason: str


_Decision = _Action | _Unknown | _Unsupported | None


def _fill_empty(f: FieldView, text: str, bank: AnswerBank, exact: bool) -> _Decision:
    """How to fill an empty field from the bank; unknown when the bank cannot answer it."""
    if f.kind in ("text", "number"):
        r = _resolve(bank, Question(text, f.kind), exact)
        return _Action(f, "type", str(r.value), r.entry_id) if r else _Unknown(_ask(f, text))
    if f.kind == "choice":
        if not f.options:  # searchable prompt: only a search lists options (§4)
            e = _saved(bank, text, exact)
            return _Action(f, "prompt", e.answer.strip(), e.id) if e else _Unknown(_ask(f, text))
        r = _resolve(bank, Question(text, "choice", f.options), exact)
        return _Action(f, "choose", str(r.value), r.entry_id) if r else _Unknown(_ask(f, text))
    if f.kind == "checkbox":
        r = _resolve(bank, Question(text, "choice", YES_NO), True)
        if r is None:
            return _Unknown(_ask(f, text))
        if r.value == "Yes":
            return _Action(f, "check", entry_id=r.entry_id)
        return _Unsupported(f"'{f.label}' is required but the saved answer is '{r.value}'")
    if f.kind == "date":
        e = _saved(bank, text, exact)
        if e is None:
            return _Unknown(_ask(f, text))
        dmy = parse_date(e.answer)
        if dmy is None:
            return _Unsupported(f"'{f.label}' needs a date as DD/MM/YYYY or YYYY-MM-DD, "
                                f"the answer bank has '{e.answer.strip()}'")
        return _Action(f, "date", entry_id=e.id, day_month_year=dmy)
    if f.kind == "multi":
        return _Unsupported(f"'{f.label}' is a required multi-select (not supported)")
    return _Unsupported(f"'{f.label}' has an unsupported input")


def _decide(f: FieldView, bank: AnswerBank, codes: set[str]) -> _Decision:
    key = field_key(f)
    if f.kind == "file" or S.HONEYPOT_ID in f.automation_id.lower():
        return None  # R15 (e)
    text = question_text(f)
    exact = _exact_only(f, text)
    empty = not f.value.strip()
    need = _Unknown(_ask(f, text)) if f.required and empty else None

    if key in NAME_KEYS and f.kind == "text":  # R15 (a)
        e = _saved(bank, text, exact)
        if e is None:
            return need
        return None if f.value == e.answer.strip() else _Action(f, "type", e.answer.strip(), e.id)

    if key == PHONE_KEY and f.kind in ("text", "number"):  # R15 (c)
        e = _saved(bank, text, exact)
        if e is None and empty:
            return need
        national = national_number(e.answer if e else f.value, codes)
        if national is None:
            if e is not None:
                return _Unsupported(f"'{f.label}': cannot reduce the saved '{e.answer.strip()}' to national digits")
            return _Unknown(_ask(f, text))  # autofill put something unreadable there: ask for the number
        if national == f.value:
            return None
        return _Action(f, "type", national, e.id if e else None)

    if key == COUNTRY_CODE_KEY and f.kind == "choice" and not f.options:  # R15 (c), prompt widget
        e = _saved(bank, text, exact)
        if empty:
            return _Action(f, "prompt", e.answer.strip(), e.id) if e else need
        if e is not None and not _same_code(e.answer, f.value):
            return _Unsupported(f"'{f.label}' is '{f.value}' but the answer bank says '{e.answer.strip()}'")
        return None

    if key == DEVICE_TYPE_KEY and f.kind == "choice" and f.options:  # R15 (c)
        r = _resolve(bank, Question(text, "choice", f.options), exact)
        if r is not None:
            return None if r.value == f.value else _Action(f, "choose", str(r.value), r.entry_id)

    if _is_address(f):  # R15 (b)
        if f.kind == "text":
            e = _saved(bank, text, exact)
            if e is not None:
                return None if f.value == e.answer.strip() else _Action(f, "type", e.answer.strip(), e.id)
            if not f.required and not empty:
                return _Action(f, "clear")
            return need
        if f.kind == "choice" and f.options:
            r = _resolve(bank, Question(text, "choice", f.options), exact)
            if r is not None:
                return None if r.value == f.value else _Action(f, "choose", str(r.value), r.entry_id)
            return need

    if not f.required:  # R15 (d): never asked, never fails the step
        if key in OPTIONAL_FILL_KEYS and empty:
            d = _fill_empty(f, text, bank, exact)
            return d if isinstance(d, _Action) else None
        return None
    if not empty:
        return None  # autofill (or the owner) already filled it
    return _fill_empty(f, text, bank, exact)


def _plan(step: StepView, bank: AnswerBank):
    codes = {_code_digits(f.value) for f in step.fields if field_key(f) == COUNTRY_CODE_KEY and f.value}
    if e := _saved(bank, BANK_QUESTION[COUNTRY_CODE_KEY], False):
        codes.add(_code_digits(e.answer))
    actions, unknown, unsupported = [], [], []
    for i, f in enumerate(step.fields):
        d = _decide(f, bank, codes)
        if isinstance(d, _Action):
            actions.append((i, d))
        elif isinstance(d, _Unknown):
            unknown.append((i, d.question))
        elif isinstance(d, _Unsupported):
            unsupported.append(d.reason)
    return actions, unknown, unsupported


def _unique(unknown: list[tuple[int, Question]]) -> tuple[Question, ...]:
    out, seen = [], set()
    for _, q in sorted(unknown, key=lambda iq: iq[0]):
        if norm(q.text) not in seen:
            seen.add(norm(q.text))
            out.append(q)
    return tuple(out)


# --- Filling ---

@runtime_checkable
class StepDriver(Protocol):
    """The DOM actions fill_step may take. There is deliberately no navigation action."""

    async def type_text(self, field: FieldView, value: str) -> None: ...

    async def clear_text(self, field: FieldView) -> None: ...

    async def choose_option(self, field: FieldView, label: str) -> None: ...

    async def prompt_options(self, field: FieldView, search: str) -> tuple[str, ...]: ...

    async def choose_prompt(self, field: FieldView, search: str, label: str) -> None: ...

    async def check(self, field: FieldView) -> None: ...

    async def set_date(self, field: FieldView, day: int, month: int, year: int) -> None: ...


async def _apply(driver: StepDriver, a: _Action) -> None:
    if a.op == "type":
        await driver.type_text(a.field, a.value)
    elif a.op == "clear":
        await driver.clear_text(a.field)
    elif a.op == "choose":
        await driver.choose_option(a.field, a.value)
    elif a.op == "prompt":
        await driver.choose_prompt(a.field, a.value, a.label)
    elif a.op == "check":
        await driver.check(a.field)
    elif a.op == "date" and a.day_month_year:
        await driver.set_date(a.field, *a.day_month_year)


async def fill_step(page, step: StepView, bank: AnswerBank, delay: Delay) -> FillOutcome:
    """Fill one step from the bank (see the module docstring). `page` is a Playwright page (or a
    StepDriver in tests). `delay` is awaited before every DOM action, for pacing."""
    if step.is_review:
        return FillOutcome((), (), None)
    driver = page if isinstance(page, StepDriver) else PlaywrightStepDriver(page)
    planned, unknown, unsupported = _plan(step, bank)
    if unsupported:
        return FillOutcome((), _unique(unknown), unsupported[0])
    ready: list[_Action] = []
    try:
        for i, a in planned:
            if a.op != "prompt":
                ready.append(a)
                continue
            # A prompt's options exist only after a search: look first (nothing is selected), so an
            # answer matching no option is asked before anything on the step is filled.
            await delay()
            options = await driver.prompt_options(a.field, a.value)
            text = question_text(a.field)
            r = _resolve(bank, Question(text, "choice", options), _exact_only(a.field, text))
            label = r.value if r is not None else (
                _pick_code(a.value, options) if field_key(a.field) == COUNTRY_CODE_KEY else None)
            if label:
                ready.append(replace(a, label=str(label)))
            elif a.field.required:
                unknown.append((i, Question(text, "choice", options) if options else Question(text, "text")))
    except (FillError, PlaywrightError) as e:
        return FillOutcome((), _unique(unknown), _reason(e))
    if unknown:
        return FillOutcome((), _unique(unknown), None)
    filled: list[int] = []
    try:
        for a in ready:
            await delay()
            await _apply(driver, a)
            if a.entry_id is not None and a.entry_id not in filled:
                filled.append(a.entry_id)
    except (FillError, PlaywrightError) as e:
        return FillOutcome(tuple(filled), (), _reason(e))
    return FillOutcome(tuple(filled), (), None)


def _reason(e: Exception) -> str:
    return str(e) if isinstance(e, FillError) else f"Workday form action failed: {str(e).splitlines()[0]}"


# --- Playwright driver ---

def _q(s: str) -> str:
    """A CSS string literal."""
    return json.dumps(s)


async def _poll(check, timeout_s: float):
    """Await `check()` until it returns something truthy or the timeout passes; returns the last value."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while True:
        got = await check()
        if got or loop.time() >= deadline:
            return got
        await asyncio.sleep(POLL_SECONDS)


class PlaywrightStepDriver:
    def __init__(self, page) -> None:
        self._page = page

    def _wrapper(self, automation_id: str):
        aid = automation_id
        return self._page.locator(
            f"[{S.FKIT_ATTR}={_q(aid)}], [data-automation-id={_q(S.FORM_FIELD_PREFIX + aid)}], "
            f"{S.FORM_FIELD}:has([id={_q(aid)}])").first

    def _text_box(self, f: FieldView):
        return self._wrapper(f.automation_id).locator(
            f':is({S.TEXT_CONTROL}):not([aria-hidden="true"]):not({S.HONEYPOT})').first

    async def type_text(self, f: FieldView, value: str) -> None:
        box = self._text_box(f)
        try:
            await box.click(timeout=ACTION_TIMEOUT_MS)
            await box.fill("", timeout=ACTION_TIMEOUT_MS)
            await box.press_sequentially(value, delay=random.randint(*TYPE_DELAY_MS),
                                         timeout=ACTION_TIMEOUT_MS + len(value) * TYPE_DELAY_MS[1])
            got = await box.input_value(timeout=ACTION_TIMEOUT_MS)
            await box.blur(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError as e:
            raise FillError(f"Could not type into '{f.label}'") from e
        if got != value:
            raise FillError(f"Typed value did not appear in '{f.label}'")

    async def clear_text(self, f: FieldView) -> None:
        box = self._text_box(f)
        try:
            await box.click(timeout=ACTION_TIMEOUT_MS)
            await box.fill("", timeout=ACTION_TIMEOUT_MS)
            got = await box.input_value(timeout=ACTION_TIMEOUT_MS)
            await box.blur(timeout=ACTION_TIMEOUT_MS)
        except PlaywrightError as e:
            raise FillError(f"Could not clear '{f.label}'") from e
        if got:
            raise FillError(f"'{f.label}' did not clear")

    # Dropdowns (§4): options exist only after a click, in a popper at the end of body.

    async def _open_listbox(self, button):
        await button.click(timeout=ACTION_TIMEOUT_MS)

        async def listbox():
            lid = await button.get_attribute("aria-controls")
            if not lid:
                return None
            lb = self._page.locator(S.LISTBOX_BY_ID.format(id=_q(lid)))
            return lb if await lb.locator(S.LISTBOX_OPTION).count() else None
        return await _poll(listbox, LISTBOX_TIMEOUT_S)

    async def _close_listbox(self, button) -> None:
        """Escape (unobserved, the usual listbox key); a second click on the button if it stays open."""
        async def closed():
            return await button.get_attribute("aria-expanded") != "true"
        try:
            if await closed():
                return
            await button.press("Escape", timeout=ACTION_TIMEOUT_MS)
            if not await _poll(closed, CLOSE_TIMEOUT_S):
                await button.click(timeout=ACTION_TIMEOUT_MS)
                await _poll(closed, CLOSE_TIMEOUT_S)
        except PlaywrightError:
            pass

    async def listbox_options(self, automation_id: str) -> tuple[str, ...]:
        button = self._wrapper(automation_id).locator(S.LISTBOX_BUTTON).first
        try:
            lb = await self._open_listbox(button)
            if lb is None:
                return ()
            texts = await lb.locator(S.LISTBOX_OPTION).evaluate_all(
                "els => els.filter(e => e.getAttribute('data-value') && e.getAttribute('aria-disabled') !== 'true')"
                ".map(e => e.textContent.replace(/\\s+/g, ' ').trim())")
            return tuple(t for t in texts if t)
        except PlaywrightError:
            return ()
        finally:
            await self._close_listbox(button)

    async def choose_option(self, f: FieldView, label: str) -> None:
        button = self._wrapper(f.automation_id).locator(S.LISTBOX_BUTTON).first
        try:
            lb = await self._open_listbox(button)
            if lb is None:
                raise FillError(f"The options of '{f.label}' did not open")
            options = lb.locator(S.LISTBOX_OPTION)
            texts = [t.strip() for t in await options.all_inner_texts()]
            if label not in texts:
                await self._close_listbox(button)
                raise FillError(f"'{label}' is no longer an option of '{f.label}'")
            await options.nth(texts.index(label)).click(timeout=ACTION_TIMEOUT_MS)

            async def chosen():
                return (await button.inner_text(timeout=ACTION_TIMEOUT_MS)).strip() == label
            if not await _poll(chosen, LISTBOX_TIMEOUT_S):
                raise FillError(f"Could not choose '{label}' for '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not choose '{label}' for '{f.label}'") from e

    # Searchable prompts (§4): virtualised list, so options are found by a server search.

    async def _prompt(self, f: FieldView):
        container = self._wrapper(f.automation_id).locator(S.PROMPT_CONTAINER).first
        if not await container.count():
            raise FillError(f"'{f.label}' offers no options to choose from")
        cid = await container.get_attribute("id") or ""
        return container, container.locator(S.PROMPT_INPUT).first, self._page.locator(S.PROMPT_POPUP.format(id=_q(cid)))

    async def _search(self, f: FieldView, search: str):
        container, box, popup = await self._prompt(f)
        await box.click(timeout=ACTION_TIMEOUT_MS)
        await box.fill("", timeout=ACTION_TIMEOUT_MS)
        await box.press_sequentially(search, delay=random.randint(*TYPE_DELAY_MS),
                                     timeout=ACTION_TIMEOUT_MS + len(search) * TYPE_DELAY_MS[1])
        await box.press("Enter", timeout=ACTION_TIMEOUT_MS)  # server search, "Search Results (n)" (#217-#218)

        async def results():
            if not await popup.count() or await popup.get_attribute(S.PROMPT_BUSY_ATTR) == "true":
                return False
            title = popup.locator(S.PROMPT_TITLE)
            return await title.count() > 0 and (await title.first.inner_text()).strip() == S.PROMPT_RESULTS_TITLE
        await _poll(results, PROMPT_TIMEOUT_S)  # no "Search Results" header in time: use what is listed
        labels = await popup.locator(S.PROMPT_OPTION).evaluate_all(
            "els => els.map(e => (e.getAttribute('data-automation-label') || e.textContent).trim())")
        return container, box, popup, tuple(x for x in labels if x)

    async def prompt_options(self, f: FieldView, search: str) -> tuple[str, ...]:
        try:
            _, box, popup, labels = await self._search(f, search)
            await box.fill("", timeout=ACTION_TIMEOUT_MS)  # leave nothing behind: no selection, no search
            await box.press("Escape", timeout=ACTION_TIMEOUT_MS)
            await _poll(lambda: _gone(popup), CLOSE_TIMEOUT_S)
        except PlaywrightError as e:
            raise FillError(f"Could not search the options of '{f.label}'") from e
        return labels

    async def choose_prompt(self, f: FieldView, search: str, label: str) -> None:
        try:
            container, _, popup, labels = await self._search(f, search)
            if label not in labels:
                raise FillError(f"'{label}' is no longer an option of '{f.label}'")
            await popup.locator(f"{S.PROMPT_OPTION}[data-automation-label={_q(label)}]").first.click(
                timeout=ACTION_TIMEOUT_MS)

            async def picked():
                pills = await container.locator(S.PROMPT_PILL).evaluate_all(
                    "els => els.map(e => (e.getAttribute('data-automation-label') || e.textContent).trim())")
                return label in pills
            if not await _poll(picked, LISTBOX_TIMEOUT_S):
                raise FillError(f"Could not choose '{label}' for '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not choose '{label}' for '{f.label}'") from e

    async def check(self, f: FieldView) -> None:
        wrapper = self._wrapper(f.automation_id)
        box = wrapper.locator(S.CHECKBOX).first

        async def ticked():
            return await box.is_checked() or await box.get_attribute("aria-checked") == "true"
        try:
            if await ticked():
                return
            try:
                await box.click(timeout=ACTION_TIMEOUT_MS)
            except PlaywrightError:  # a styled box may cover the input: its label toggles it too
                bid = await box.get_attribute("id")
                await wrapper.locator(f"label[for={_q(bid or '')}]").first.click(timeout=ACTION_TIMEOUT_MS)
            if not await _poll(ticked, CLOSE_TIMEOUT_S):
                raise FillError(f"Could not tick '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not tick '{f.label}'") from e

    async def set_date(self, f: FieldView, day: int, month: int, year: int) -> None:
        """Type into the date spinbuttons (typing into them is unobserved, §13)."""
        wrapper = self._wrapper(f.automation_id).locator(S.DATE_WRAPPER).first
        try:
            for sel, n in ((S.DATE_DAY, day), (S.DATE_MONTH, month), (S.DATE_YEAR, year)):
                box = wrapper.locator(sel)
                if not await box.count():
                    continue
                await box.first.click(timeout=ACTION_TIMEOUT_MS)
                await box.first.press_sequentially(str(n), delay=random.randint(*TYPE_DELAY_MS),
                                                   timeout=ACTION_TIMEOUT_MS * 2)
                got = (await box.first.input_value(timeout=ACTION_TIMEOUT_MS)).strip()
                if not got.isdigit() or int(got) != n:
                    raise FillError(f"Could not set the date in '{f.label}'")
        except PlaywrightError as e:
            raise FillError(f"Could not set the date in '{f.label}'") from e


async def _gone(locator) -> bool:
    return not await locator.count()


# --- Reading ---

_READ_JS = """
(s) => {
  const clean = t => (t || '').replace(/\\s+/g, ' ').trim();
  const unmarked = el => {
    if (!el) return '';
    const c = el.cloneNode(true);
    c.querySelectorAll(s.mark).forEach(a => a.remove());
    return clean(c.textContent).replace(/\\s*\\*$/, '');
  };
  const shown = e => !!e && !e.closest('[hidden], [aria-hidden="true"]') && e.getClientRects().length > 0 && !e.disabled;
  const titleEl = document.querySelector(s.title);
  const title = titleEl ? clean(titleEl.textContent) : '';
  const review = !!document.querySelector(s.review);
  let root = null;
  for (const c of s.containers) { root = document.querySelector(c); if (root) break; }
  root = root || document.querySelector(s.root);
  const fields = [];
  if (!root || review) return {title, review, fields};
  for (const w of root.querySelectorAll(s.field)) {
    if (w.parentElement && w.parentElement.closest(s.field)) continue;
    const key = w.getAttribute('data-automation-id').slice(s.prefix.length);
    let kind = null, control = null, value = '', listbox = false;
    const btn = w.querySelector(s.listbox), prompt = w.querySelector(s.prompt);
    const dateEl = w.querySelector(s.date), file = w.querySelector(s.file);
    if (btn) {
      kind = 'choice'; control = btn; listbox = true;
      value = btn.getAttribute('value') ? clean(btn.textContent) : '';
    } else if (prompt) {
      control = prompt.querySelector(s.promptInput) || prompt;
      kind = s.multiKeys.includes(key) ? 'multi' : 'choice';
      value = [...prompt.querySelectorAll(s.pill)].map(p => p.getAttribute('data-automation-label') || clean(p.textContent)).join(', ');
    } else if (dateEl) {
      kind = 'date'; control = dateEl;
      value = [s.day, s.month, s.year].map(q => dateEl.querySelector(q)).filter(Boolean)
        .map(i => clean(i.value)).filter(Boolean).join('/');
    } else if (file) {
      kind = 'file'; control = w.querySelector(s.selectFiles) || file;
      value = [...w.querySelectorAll(s.fileName)].map(e => clean(e.textContent)).join(', ');
    } else {
      const ta = [...w.querySelectorAll('textarea')].find(shown);
      const box = [...w.querySelectorAll(s.checkbox)].find(shown);
      const inp = [...w.querySelectorAll(s.textControl)].find(i => i.tagName === 'INPUT' && shown(i) && !i.matches(s.honeypot));
      if (ta) { kind = 'text'; control = ta; value = ta.value; }
      else if (box) { kind = 'checkbox'; control = box; value = (box.checked || box.getAttribute('aria-checked') === 'true') ? 'true' : ''; }
      else if (inp) { kind = inp.type === 'number' ? 'number' : 'text'; control = inp; value = inp.value; }
    }
    if (!kind || control.matches(s.honeypot) || !shown(kind === 'file' ? w : control)) continue;
    const cid = control.id || '';
    const labelEl = (cid && w.querySelector('label[for="' + CSS.escape(cid) + '"]')) || w.querySelector('legend') || w.querySelector('label');
    const aria = control.getAttribute('aria-label') || '';
    let label = unmarked(labelEl) || clean(aria.replace(/ Required$/, ''));
    if (kind === 'checkbox') {
      // A bare "I agree" gets its section heading and the instructions above it: each company's own wording.
      const group = w.closest(s.section);
      const heading = group && document.getElementById(group.getAttribute('aria-labelledby'));
      const notes = group ? [...group.querySelectorAll(s.instructions)]
        .filter(n => n.compareDocumentPosition(w) & Node.DOCUMENT_POSITION_FOLLOWING) : [];
      const note = notes.length ? clean(notes[notes.length - 1].textContent) : '';
      label = [heading ? clean(heading.textContent) + ':' : '', note, label].filter(Boolean).join(' ');
    }
    const required = !!(labelEl && labelEl.querySelector(s.mark)) || control.getAttribute('aria-required') === 'true'
      || aria.endsWith(s.requiredSuffix);
    const aid = w.getAttribute(s.fkit) || key || cid;
    if (!aid) continue;
    fields.push({aid, label, kind, required, value: (value || '').trim(), listbox});
  }
  return {title, review, fields};
}
"""
_READ_ARGS = {
    "title": S.STEP_TITLE, "review": S.REVIEW_PAGE, "containers": list(S.STEP_CONTAINERS), "root": S.APPLY_FLOW_ROOT,
    "field": S.FORM_FIELD, "prefix": S.FORM_FIELD_PREFIX, "fkit": S.FKIT_ATTR, "mark": S.REQUIRED_MARK,
    "requiredSuffix": S.REQUIRED_SUFFIX, "listbox": S.LISTBOX_BUTTON, "prompt": S.PROMPT_CONTAINER,
    "promptInput": S.PROMPT_INPUT, "pill": S.PROMPT_PILL, "multiKeys": sorted(S.MULTI_PROMPT_KEYS),
    "date": S.DATE_WRAPPER, "day": S.DATE_DAY, "month": S.DATE_MONTH, "year": S.DATE_YEAR,
    "file": S.FILE_INPUT, "selectFiles": S.SELECT_FILES_BUTTON, "fileName": S.FILE_ITEM_NAME,
    "checkbox": S.CHECKBOX, "textControl": S.TEXT_CONTROL, "honeypot": S.HONEYPOT,
    "section": S.SECTION_GROUP, "instructions": S.INSTRUCTIONAL_TEXT,
}
_PENDING_JS = """
(s) => {
  const q = document.querySelector(s.questions);
  if (q && !q.querySelector(s.field)) return true;
  const exp = document.querySelector(s.myExp);
  const edu = exp && exp.querySelector(s.education);
  return !!edu && !edu.querySelector(s.field) && !edu.querySelector(s.add);
}
"""
_PENDING_ARGS = {"questions": S.QUESTIONS_PAGE, "field": S.FORM_FIELD, "myExp": S.MY_EXPERIENCE_PAGE,
                 "education": S.EDUCATION_SECTION, "add": S.ADD_BUTTON}


async def read_step(page) -> StepView:
    """The step on screen: title, Review marker and its fields. Each dropdown is opened once to read
    its options and closed again (Escape). Prompts list no options here. Waits (bounded) for the
    late-rendering Education section and Application Questions."""
    async def settled():
        return not await page.evaluate(_PENDING_JS, _PENDING_ARGS)
    await _poll(settled, LATE_CONTENT_TIMEOUT_S)
    data = await page.evaluate(_READ_JS, _READ_ARGS)
    if data["review"]:
        return StepView(data["title"], (), True)
    driver = PlaywrightStepDriver(page)
    fields = []
    for r in data["fields"]:
        options = await driver.listbox_options(r["aid"]) if r["listbox"] else ()
        fields.append(FieldView(r["aid"], r["label"], r["kind"], options, r["required"], r["value"]))
    return StepView(data["title"], tuple(fields), False)
