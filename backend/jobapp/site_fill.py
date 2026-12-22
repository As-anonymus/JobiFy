"""Fills the form on a company's own site from the Answer bank, when the owner presses "Fill this page".

What it does: types saved answers into empty boxes, picks matching choices, attaches the resume, and colours
each box (green: a saved answer to this very question; yellow: a similar one, check it; red: no answer).
What it never does: press Next or Submit, type a password or a code, tick a consent box, change something the
owner typed, or make an answer up. The button lives in an isolated script world: the site cannot press it."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import wanted
from .answers import AnswerBank, Question, canon, norm, record_answer, same_question, value_for
from .effort import on_host
from .models import AnswerEntry
from .timeutil import now_utc

log = logging.getLogger(__name__)

STEP_MS = 2_000
OPTIONS_MS = 1_800
RESUME_SETTLE_S = 2.5  # many sites read the resume and fill boxes themselves: those come first
WORLD = "jobify"
BINDING = "jobifyCall"
_JS = Path(__file__).with_name("site_fill.js")
_BAR = Path(__file__).with_name("site_fill_bar.js")
# Never filled: other people's sign-in pages and social sites.
OFF_LIMITS = ("accounts.google.com", "linkedin.com", "facebook.com", "login.microsoftonline.com", "live.com",
              "appleid.apple.com", "github.com", "indeed.com", "naukri.com")

_NEVER = re.compile(r"password|passcode|captcha|\botp\b|verification code|one.time|security (?:code|question|answer)"
                    r"|\bsearch\b|card number|\bcvv\b|account number|\bifsc\b|\baadha?ar\b|\bpan (?:card|number|no)\b"
                    r"|passport|social security|\bssn\b", re.I)
_RESUME = re.compile(r"resum|\bcv\b|curriculum", re.I)
_NOT_RESUME = re.compile(r"cover|photo|picture|avatar|transcript|certificate|portfolio|letter|payslip|salary", re.I)
_CODES = {"given-name": "First name", "family-name": "Last name", "tel": "Phone number", "tel-national": "Phone number",
          "postal-code": "Postal code", "address-line1": "Address line 1", "street-address": "Address line 1",
          "address-level2": "City", "address-level1": "State", "country-name": "Country"}
# The same plain field under another name -> the bank's own label (tried in order).
_SAME: tuple[tuple[re.Pattern, tuple[str, ...]], ...] = tuple((re.compile(p), names) for p, names in (
    (r"(?:legal )?(?:first|given) name(?: s)?", ("First name",)),
    (r"(?:legal )?(?:last|family) name|surname", ("Last name",)),
    (r"(?:mobile|phone|contact|cell)(?: phone)?(?: number| no)?|telephone", ("Phone number",)),
    (r"linkedin(?: profile| url| profile url| profile link| link)*", ("LinkedIn URL",)),
    (r"github(?: profile| url| link)*", ("GitHub URL", "GitHub")),
    (r"(?:portfolio|website|personal website|portfolio url|portfolio website)", ("Portfolio URL", "Website")),
    (r"current (?:location|city)|location(?: city)?|where are you (?:based|located)", ("Current location", "City")),
    (r"(?:school|university|college|institution)(?: name)?(?: or university| or college)?",
     ("School", "School or University", "Education \u2014 School or University")),
    (r"(?:highest )?(?:degree|qualification|education)(?: level)?", ("Degree", "Highest degree")),
    (r"field of study|major|discipline|speciali[sz]ation", ("Field of study",)),
    (r"(?:total )?(?:years of )?(?:work )?experience(?: in years| years)?|total years of experience",
     ("Total experience (years)",)),
    (r"notice period(?: in days)?", ("Notice period",)),
    (r"current (?:ctc|salary|compensation)", ("Current CTC",)),
    (r"expected (?:ctc|salary|compensation)|salary expectations?", ("Expected CTC",)),
    (r"(?:pin|zip|postal) ?code", ("Postal code",)),
))
_ASKING = re.compile(r"^(?:what (?:is|s) |please )?(?:enter |mention |provide |share |specify )?(?:your )?")
_EMAIL = re.compile(r"(?:your |confirm |re enter |confirm your )?(?:e ?mail)(?: address| id)*(?: confirmation)?")
_FULL_NAME = re.compile(r"(?:your |full |legal |candidate |applicant )*name(?: as per .*)?")
# Rupees or lakhs, days or months: sites differ, so even an exact answer is one to check.
_UNITS = re.compile(r"\b(?:ctc|cctc|ectc|salary|compensation|pay|notice|experience)\b")
_LOOSE = ("Total experience (years)", "Notice period", "Current CTC", "Expected CTC", "Degree")


@dataclass(frozen=True)
class Choice:
    value: str | tuple[str, ...]
    level: str  # "green" | "yellow"


async def _call(frame, expression: str):
    """Run one of site_fill.js's functions in the page, leaving no names behind there."""
    return await frame.evaluate("(() => {\n" + _JS.read_text() + "\nreturn " + expression + ";\n})()")


def _saved(bank: AnswerBank, label: str, q: Question) -> str | tuple[str, ...] | None:
    entry = bank.match_exact(Question(label))
    got = value_for(entry, q) if entry is not None else None
    return got.value if got is not None else None


def choose(field: dict, bank: AnswerBank, email: str) -> Choice | None:
    """The saved answer for one box, or None. Pure: everything the page says comes in as `field`."""
    label = (field.get("label") or "").strip()
    kind = field.get("kind") or "text"
    text = norm(label)
    if not text or _NEVER.search(label):
        return None
    q = Question(label, kind, tuple(field.get("options") or ()))
    typed = kind in ("text", "number")
    if typed and (field.get("type") == "email" or field.get("code") == "email" or _EMAIL.fullmatch(text)):
        return Choice(email, "green") if email else None
    if typed and (field.get("code") == "name" or _FULL_NAME.fullmatch(text)):
        first, last = _saved(bank, "First name", Question("First name")), _saved(bank, "Last name", Question("Last name"))
        return Choice(f"{first} {last}", "green") if first and last else None
    # The question itself comes first: the owner may have saved an answer for exactly this wording.
    exact = bank.match_exact(q)
    if exact is not None:
        got = value_for(exact, q)
        return Choice(got.value, "yellow" if _UNITS.search(text) else "green") if got is not None else None
    plain = _ASKING.sub("", text)
    names = next((n for rx, n in _SAME if rx.fullmatch(plain)), None)
    if names is None and field.get("code") in _CODES:
        names = (_CODES[field["code"]],)
    for name in names or ():
        value = _saved(bank, name, q)
        if value is not None:
            return Choice(value, "yellow" if name in _LOOSE else "green")
    hit = bank.match_how(q)
    if hit is None:
        return None
    got = value_for(hit[0], q)
    if got is None:
        return None
    return Choice(got.value, "green" if same_question(hit[0], canon(q.text)) and not _UNITS.search(text) else "yellow")


def resume_box(files: list[dict]) -> tuple[int, str] | None:
    """Which file box takes the resume: one that says so (green), else the first that could (yellow)."""
    def said(f: dict) -> str:
        return f"{f.get('label') or ''} {f.get('name') or ''}"

    for i, f in enumerate(files):
        if _RESUME.search(said(f)) and not re.search(r"cover", said(f), re.I):
            return i, "green"
    for i, f in enumerate(files):
        if not _NOT_RESUME.search(said(f)) and not re.search(r"image|video", f.get("accept") or ""):
            return i, "yellow"
    return None


class SiteFiller:
    """One company-site job being filled in the app's Chrome window (or its live view)."""

    def __init__(self, session_factory: Callable[[], Session], *, company: str, email: str, resume: Path | None,
                 frame_ok: Callable[[str], bool], touch: Callable[[], None] = lambda: None) -> None:
        self._session_factory, self._company, self._email = session_factory, company, email
        self._resume, self._frame_ok, self._touch = resume, frame_ok, touch
        self._busy = asyncio.Lock()
        self._asked: list[tuple[object, str, Question]] = []  # (frame, box, question) the owner may answer by hand
        self._pages: list[object] = []
        self._tasks: set[asyncio.Task] = set()

    # -- the bar on the page ---------------------------------------------------------------------------

    async def attach(self, page) -> None:
        """Put the JobiFy bar on this page, and on every page it goes to next."""
        if page in self._pages:
            return
        self._pages.append(page)
        cdp = await page.context.new_cdp_session(page)

        def called(event: dict) -> None:
            if event.get("name") == BINDING:
                task = asyncio.get_running_loop().create_task(self._pressed(page, cdp, event))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

        cdp.on("Runtime.bindingCalled", called)
        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Runtime.addBinding", {"name": BINDING, "executionContextName": WORLD})
        await cdp.send("Page.addScriptToEvaluateOnNewDocument",
                       {"source": _BAR.read_text(), "worldName": WORLD, "runImmediately": True})

    async def _pressed(self, page, cdp, event: dict) -> None:
        try:
            what = json.loads(event.get("payload") or "{}").get("do")
        except ValueError:
            return
        try:
            said = (await self.fill(page))["text"] if what == "fill" else (await self.learn())["text"]
        except Exception as e:  # never log what is on the page
            log.warning("filling a company form failed (%s)", type(e).__name__)
            said = "Couldn't fill this page. Fill it yourself, or try again."
        try:
            await cdp.send("Runtime.evaluate", {"contextId": event["executionContextId"],
                                                "expression": f"jobifySay({json.dumps(said)})"})
        except Exception:
            pass  # the page moved on meanwhile

    # -- filling ---------------------------------------------------------------------------------------

    def _frames(self, page) -> list:
        top = page.main_frame
        return [f for f in page.frames if f is top or (f.url.startswith("https://") and self._frame_ok(f.url))]

    async def _scan(self, page) -> list[tuple[object, dict]]:
        found = []
        for frame in self._frames(page):
            try:
                found += [(frame, f) for f in await _call(frame, "jobifyScan()")]
            except PlaywrightError:
                continue  # a frame that went away
        return found

    async def fill(self, page) -> dict:
        """Fill what is empty on the page as it is now; {"filled", "check", "left", "text"}."""
        if self._busy.locked():
            return {"filled": 0, "check": 0, "left": 0, "text": "Already filling this page"}
        async with self._busy:
            self._touch()
            if urlsplit(page.url).scheme not in ("http", "https") or on_host(page.url, OFF_LIMITS):
                return {"filled": 0, "check": 0, "left": 0, "text": "Open the company's application form first"}
            with self._session_factory() as session:
                bank = AnswerBank(list(session.scalars(select(AnswerEntry))))
                session.expunge_all()
            boxes = await self._scan(page)
            count = {"green": 0, "yellow": 0, "red": 0}
            if await self._attach_resume(boxes, count):
                await asyncio.sleep(RESUME_SETTLE_S)
                boxes = await self._scan(page)
            unknown: list[Question] = []
            for frame, f in boxes:
                if f["kind"] == "file":
                    if f["required"] and not f["filled"]:
                        await self._paint(frame, f["ref"], "red")
                        count["red"] += 1
                    continue
                if f["filled"]:
                    continue
                q = Question(f["label"], f["kind"], tuple(f["options"]))
                level = None
                if f["kind"] != "consent" and not f["secret"]:
                    pick = choose(f, bank, self._email)
                    if pick is not None and await self._put(frame, f, pick.value):
                        level = pick.level
                if level is None:
                    if not f["required"]:
                        continue
                    level = "red"
                    if f["kind"] != "consent" and not f["secret"] and not _NEVER.search(f["label"]) and not f["long"]:
                        unknown.append(q)
                count[level] += 1
                await self._paint(frame, f["ref"], level)
                if level != "green" and f["kind"] != "consent" and not f["secret"] and not f["long"]:
                    self._asked = [a for a in self._asked if a[:2] != (frame, f["ref"])] + [(frame, f["ref"], q)]
            if unknown:
                with self._session_factory() as session:
                    for q in unknown:
                        wanted.note(session, q, self._company, now_utc())
                    session.commit()
            return {"filled": count["green"] + count["yellow"], "check": count["yellow"], "left": count["red"],
                    "text": self._say(count, len(boxes))}

    @staticmethod
    def _say(count: dict, boxes: int) -> str:
        filled, check, left = count["green"] + count["yellow"], count["yellow"], count["red"]
        if not boxes:
            return "No form on this page yet. Open the application form, then press Fill this page."
        if not filled and not left:
            return "Nothing left to fill here. Check the page, then press Next or Submit yourself."
        parts = [f"Filled {filled}"]
        if check:
            parts.append(f"check {check} in yellow")
        if left:
            parts.append(f"{left} left for you in red")
        return " \u00b7 ".join(parts)

    async def _attach_resume(self, boxes, count: dict) -> bool:
        files = [(fr, f) for fr, f in boxes if f["kind"] == "file"]
        at = resume_box([f for _, f in files])
        if at is None or self._resume is None or not Path(self._resume).is_file():
            return False
        frame, f = files[at[0]]
        if f["filled"]:
            return False
        try:
            await frame.locator(f'[data-jobify="{f["ref"]}"]').first.set_input_files(str(self._resume), timeout=STEP_MS)
        except PlaywrightError:
            return False
        count[at[1]] += 1
        await self._paint(frame, f["ref"], at[1])
        return True

    async def _put(self, frame, f: dict, value) -> bool:
        """True once the page holds the value."""
        box = frame.locator(f'[data-jobify="{f["ref"]}"]').first
        try:
            if f["how"] == "select":
                await box.select_option(label=value, timeout=STEP_MS)
                return True
            if f["how"] in ("radio", "checks"):
                for one in (value if isinstance(value, tuple) else (value,)):
                    ref = f["refs"][f["options"].index(one)]
                    await _call(frame, f"jobifyTick({json.dumps(ref)})")
                return await _call(frame, f"jobifyTicked({json.dumps(f['refs'])})")
            if isinstance(value, tuple):
                return False
            if f["how"] == "combo":
                return await self._pick(frame, box, value)
            if f["type"] == "number" and not re.fullmatch(r"-?\d+(\.\d+)?", value):
                return False
            if f["max"] and len(value) > f["max"]:
                return False
            await box.fill(value, timeout=STEP_MS)
            return bool(await box.input_value(timeout=STEP_MS))
        except (PlaywrightError, ValueError, IndexError):
            return False

    async def _pick(self, frame, box, value: str) -> bool:
        """A made-up dropdown: type the answer and take the one choice that says the same. Else leave it empty."""
        await box.click(timeout=STEP_MS)
        try:
            await box.fill(value, timeout=700)
        except PlaywrightError:
            pass  # a button-like dropdown: its list is already open
        options = frame.locator('[role="option"]:visible')
        want = norm(value)
        for _ in range(int(OPTIONS_MS / 300)):
            await asyncio.sleep(0.3)
            texts = [norm(t) for t in await options.all_inner_texts()]
            same = [i for i, t in enumerate(texts) if t == want]
            if len(same) == 1:
                await options.nth(same[0]).click(timeout=STEP_MS)
                return True
        try:
            await box.fill("", timeout=700)
        except PlaywrightError:
            pass
        await box.press("Escape", timeout=STEP_MS)
        return False

    async def _paint(self, frame, ref: str, level: str) -> None:
        try:
            await _call(frame, f"jobifyPaint({json.dumps(ref)}, {json.dumps(level)})")
        except PlaywrightError:
            pass

    # -- learning --------------------------------------------------------------------------------------

    async def learn(self) -> dict:
        """Save what the owner typed into the yellow and red boxes, for the next form. Only on their press."""
        async with self._busy:
            self._touch()
            got: list[tuple[Question, str]] = []
            for frame, ref, q in self._asked:
                try:
                    value = await _call(frame, f"jobifyRead({json.dumps(ref)})")
                except PlaywrightError:
                    continue
                if value and value.strip() and wanted.askable(q.text):
                    got.append((q, value.strip()))
            with self._session_factory() as session:
                for q, value in got:
                    record_answer(session, q, value)
                session.commit()
            n = len(got)
            return {"saved": n, "text": f"Saved {n} answer{'' if n == 1 else 's'} for next time" if n
                    else "Nothing new to save. Answer the yellow or red boxes first."}
