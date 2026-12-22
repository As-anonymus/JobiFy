"""Drive Greenhouse's hosted application form (job-boards.greenhouse.io/embed/job_app): text inputs by
id, react-select comboboxes (type, then pick the matching option), checkbox fieldsets and the resume
file input. Never solves or works around a challenge: `challenge()` only reports one."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from playwright.async_api import Page

from jobapp.portals.greenhouse.plan import Fill

OPTION_WAIT_MS = 4000
# After the resume upload, Greenhouse reads the file and re-renders the contact fields (seen on NiCE,
# 2026-12-14: first/last name, email, phone and country came back empty). Wait for that, up to this long.
PARSE_WAIT_MS = 10000
# The attached file's name shows under the button once the form has it; a file attached before the form is
# ready is dropped silently (live NiCE, 2026-12-14).
ATTACH_WAIT_MS = 5000
_THANKS = re.compile(r"thank you for applying|application (has been |was )?(submitted|received)|"
                     r"we('ve| have) received your application", re.I)
_CODE_PAGE = re.compile(r"security code", re.I)
_CLOSED = re.compile(r"no longer accepting applications|job (is )?no longer (open|available)|"
                     r"(job|page) (was )?not found", re.I)
_CHALLENGE_FRAMES = ("challenges.cloudflare.com", "recaptcha/api2/bframe", "recaptcha/enterprise/bframe",
                     "hcaptcha.com")


class FillError(Exception):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _attr(name: str, value: str) -> str:
    return f'[{name}="' + value.replace("\\", "\\\\").replace('"', '\\"') + '"]'


def _css_id(field_id: str) -> str:
    return _attr("id", field_id)


# The question list's field name and the form's element id, where they differ.
_PAGE_IDS = {"location": "candidate-location"}


async def _combobox(page: Page, fill: Fill):
    for field_id in (_PAGE_IDS.get(fill.field_id), fill.field_id):
        box = page.locator(f"input{_css_id(field_id)}[role=combobox]") if field_id else None
        if box is not None and await box.count():
            return box.first
    if fill.label:  # demographic questions have no stable id: find the combobox by its label
        by_label = page.get_by_role("combobox", name=fill.label, exact=True)
        if await by_label.count():
            return by_label.first
    return None


async def _pick(page: Page, fill: Fill, value: str, loose: bool) -> None:
    box = await _combobox(page, fill)
    if box is None:
        raise FillError(f"no field for “{fill.label}”")
    options = page.locator("[role=option]:visible")
    for attempt in range(2):  # a re-render (resume parsing) can swallow the first open
        await box.click()
        await box.fill("")
        await box.type(value if loose else value[:40], delay=20)
        try:
            await options.first.wait_for(state="visible", timeout=OPTION_WAIT_MS)
            break
        except Exception:
            if attempt:
                raise FillError(f"no matching option for “{fill.label}”")
    texts = [t.strip() for t in await options.all_inner_texts()]
    want = _norm(value)
    index = next((i for i, t in enumerate(texts) if _norm(t) == want), None)
    if index is None and loose:  # a country ("India +91") or a place ("Bengaluru, Karnataka, India")
        index = next((i for i, t in enumerate(texts) if _norm(t).startswith(want)), None)
    if index is None:
        raise FillError(f"no matching option for “{fill.label}”")
    await options.nth(index).click()


async def _check(page: Page, fill: Fill) -> None:
    group = page.locator(f"fieldset{_css_id(fill.field_id)}")
    if not await group.count():
        for value in fill.value:  # a multi-select combobox
            await _pick(page, fill, value, loose=False)
        return
    boxes = group.locator("input[type=checkbox]")
    labels = {}
    for i in range(await boxes.count()):
        cb = boxes.nth(i)
        cb_id = await cb.get_attribute("id") or ""
        label = group.locator("label" + _attr("for", cb_id))
        text = await label.first.inner_text() if cb_id and await label.count() else ""
        labels[_norm(text)] = cb
    for value in fill.value:
        cb = labels.get(_norm(value))
        if cb is None:
            raise FillError(f"no matching option for “{fill.label}”")
        await cb.check()


async def _fill_one(page: Page, f: Fill) -> None:
    if f.kind == "text":
        field = page.locator(_css_id(f.field_id))
        if not await field.count():
            raise FillError(f"no field for “{f.label}”")
        await field.first.fill(str(f.value))
    elif f.kind in ("choice", "location"):
        await _pick(page, f, str(f.value), loose=f.kind == "location" or f.field_id == "country")
    elif f.kind == "multi":
        await _check(page, f)
    elif f.kind == "check":
        box = page.locator(f"input[type=checkbox]{_css_id(f.field_id)}")
        if not await box.count():
            raise FillError(f"no field for “{f.label}”")
        await box.first.check()


async def _chosen(page: Page, f: Fill) -> str:
    """The value a combobox shows now ("" when nothing is chosen or it can't be read)."""
    box = await _combobox(page, f)
    if box is None:
        return ""
    # the dropdown's own box: react-select's "select__control" (live) or the fixture's "select"
    own = ("xpath=ancestor::*[contains(concat(' ', normalize-space(@class), ' '), ' select__control ')"
           " or contains(concat(' ', normalize-space(@class), ' '), ' select ')][1]")
    shown = box.locator(own).locator("xpath=.//*[contains(@class,'select__single-value')]")
    try:
        return (await shown.first.inner_text(timeout=1000)).strip() if await shown.count() else ""
    except Exception:
        return ""


async def _empty(page: Page, f: Fill) -> bool:
    if f.kind == "text":
        field = page.locator(_css_id(f.field_id))
        return bool(await field.count()) and not (await field.first.input_value()).strip()
    if f.kind in ("choice", "location"):
        return not await _chosen(page, f)
    return False


async def _file_shown(page: Page, f: Fill, timeout_ms: int) -> bool:
    try:
        await page.get_by_text(Path(str(f.value)).name).first.wait_for(state="visible", timeout=timeout_ms)
        return True
    except Exception:
        return False


async def _attach(page: Page, f: Fill) -> None:
    """Attach the file and see its name on the page; once more if the form dropped it."""
    for _ in range(2):
        field = page.locator(f"input[type=file]{_css_id(f.field_id)}")
        if not await field.count():
            raise FillError(f"no field for “{f.label}”")
        await field.first.set_input_files(str(f.value))
        if await _file_shown(page, f, ATTACH_WAIT_MS):
            return
    raise FillError(f"the file didn't attach for “{f.label}”")


async def fill_form(page: Page, fills: tuple[Fill, ...]) -> None:
    """Wait for the form to be ready (a late start wipes what was typed and drops attached files), attach
    the files, fill the rest, then fill again anything found empty and re-attach a file no longer shown."""
    try:
        await page.wait_for_load_state("networkidle", timeout=PARSE_WAIT_MS)
    except Exception:
        pass  # still busy: the checks below catch what a late start undoes
    files = [f for f in fills if f.kind == "file"]
    for f in files:
        await _attach(page, f)
    rest = [f for f in fills if f.kind != "file"]
    for f in rest:
        await _fill_one(page, f)
    for f in rest:
        if await _empty(page, f):
            await _fill_one(page, f)
    for f in files:
        if not await _file_shown(page, f, 500):
            await _attach(page, f)


async def challenge(page: Page) -> bool:
    """A visible CAPTCHA / bot check (Cloudflare Turnstile, reCAPTCHA challenge, hCaptcha)."""
    frames = page.locator("iframe")
    for i in range(await frames.count()):
        fr = frames.nth(i)
        src = (await fr.get_attribute("src") or "") + " " + (await fr.get_attribute("title") or "")
        if any(k in src.lower() for k in _CHALLENGE_FRAMES) or "security challenge" in src.lower():
            if not await fr.is_visible():
                continue
            box = await fr.bounding_box()  # a parked challenge frame sits off-screen (top: -10000px)
            if box and box["width"] > 20 and box["height"] > 20 and box["x"] + box["width"] > 0 \
                    and box["y"] + box["height"] > 0:
                return True
    return False


async def page_text(page: Page) -> str:
    try:
        return await page.locator("body").inner_text(timeout=3000)
    except Exception:
        return ""


async def field_errors(page: Page) -> list[str]:
    out: list[str] = []
    for el in await page.locator("[aria-invalid=true]").all():
        el_id = await el.get_attribute("id") or ""
        err = page.locator(_css_id(f"{el_id}-error")) if el_id else None
        text = (await err.first.inner_text()).strip() if err is not None and await err.count() else ""
        label = page.locator("label" + _attr("for", el_id)) if el_id else None
        name = (await label.first.inner_text()).strip().rstrip("*") if label is not None and await label.count() else el_id
        out.append(f"{name}: {text}" if text else name)
    return [e for e in dict.fromkeys(out) if e]


async def outcome(page: Page, wait_s: float = 30.0, poll_s: float = 0.5) -> str:
    """After Submit: "applied", "code", "errors", "challenge", or "unknown" when nothing settled."""
    waited = 0.0
    while True:
        text = await page_text(page)
        # The form's own text may mention "received your application": only a page without it counts.
        if _THANKS.search(text) and not await page.locator("#application-form:visible").count():
            return "applied"
        if _CODE_PAGE.search(text) and await page.locator("input:visible").count():
            return "code"
        if await challenge(page):
            return "challenge"
        if await page.locator("[aria-invalid=true]").count():
            return "errors"
        if waited >= wait_s:
            return "unknown"
        await asyncio.sleep(poll_s)
        waited += poll_s


_CODE_INPUT = ("input[id*=security i]:visible, input[name*=security i]:visible, input[aria-label*=code i]:visible, "
               "input[id*=code i]:visible")


async def enter_code(page: Page, code: str) -> None:
    """Type the code into the code box(es) only; never into another field."""
    cells = page.locator(_CODE_INPUT)
    n = await cells.count()
    if n == 0:
        raise FillError("no security code box on the page")
    if n > 1:
        for i, ch in enumerate(code[:n]):
            await cells.nth(i).fill(ch)
    else:
        await cells.first.fill(code)
    await page.get_by_role("button", name=re.compile(r"submit", re.I)).first.click()


async def closed(page: Page) -> bool:
    if await page.locator("#application-form, form").count():
        return False
    return bool(_CLOSED.search(await page_text(page)))
