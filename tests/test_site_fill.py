"""Filling a company's own form: what is chosen (pure), and a real headless Chrome on practice forms."""
import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import site_fill
from jobapp.answers import AnswerBank
from jobapp.models import AnswerEntry, WantedAnswer
from jobapp.site_fill import SiteFiller, choose, resume_box

SAVED = {"First name": "Asha", "Last name": "Rao", "Phone number": "9800000000", "Current location": "Pune",
         "LinkedIn URL": "https://www.linkedin.com/in/asha", "Notice period": "30 days", "Current CTC": "1200000",
         "Education \u2014 School or University": "Pune University", "Country": "India",
         "Are you willing to relocate to Bangalore?": "Yes", "Preferred work mode": "Hybrid",
         "Are you legally authorized to work in India?": "Yes"}


def bank(**more):
    return AnswerBank([AnswerEntry(id=i, label=k, answer=v, aliases=[], kind="text")
                       for i, (k, v) in enumerate({**SAVED, **more}.items(), 1)])


def field(label, kind="text", options=(), **more):
    return {"label": label, "kind": kind, "options": list(options), "type": "text", "code": "", "name": "", **more}


@pytest.mark.parametrize("f,want", [
    (field("Email address"), ("me@example.com", "green")),
    (field("Full name"), ("Asha Rao", "green")),
    (field("Name"), ("Asha Rao", "green")),
    (field("Mobile number"), ("9800000000", "green")),
    (field("LinkedIn profile URL"), ("https://www.linkedin.com/in/asha", "green")),
    (field("University"), ("Pune University", "green")),
    (field("Notice period (in days)"), ("30 days", "yellow")),
    (field("Current salary"), ("1200000", "yellow")),
    (field("Are you willing to relocate to Bangalore?", "choice", ("Yes", "No")), ("Yes", "green")),
    (field("What is your current CTC?", "text"), ("1200000", "yellow")),
    (field("Given", code="given-name"), ("Asha", "green")),
])
def test_known_boxes(f, want):
    got = choose(f, bank(), "me@example.com")
    assert (got.value, got.level) == want


@pytest.mark.parametrize("f", [
    field("Password"), field("Enter the OTP"), field("Search jobs"), field("PAN number"),
    field("Why do you want to work here?"), field("Company name"), field("Reference's name and email"),
    field("Emergency contact first name"), field("Years of experience in Kubernetes"),
    field("Are you willing to relocate to Bangalore?", "choice", ("Maybe", "Later")), field(""),
])
def test_what_is_never_guessed(f):
    assert choose(f, bank(**{"Password": "x", "PAN number": "y"}), "me@example.com") is None


def test_which_file_box_takes_the_resume():
    box = lambda label, accept="": {"label": label, "accept": accept}  # noqa: E731
    assert resume_box([box(""), box("Resume / CV")]) == (1, "green")
    assert resume_box([box(""), box("Additional documents")]) == (0, "yellow")
    assert resume_box([box("Photo"), box("", "image/*"), box("Upload a file")]) == (2, "yellow")
    assert resume_box([box("Cover letter"), box("Profile picture")]) is None and resume_box([]) is None


CSP = "default-src 'none'; script-src 'nonce-a'; style-src 'nonce-a'; frame-src https://jobs.lever.co https://ads.example.net"
MAIN = """<!doctype html><title>Apply</title><style nonce=a>.h{display:none}</style>
<form id=form>
 <label for=n>Full name *</label><input id=n required>
 <label>Email<input type=email name=email required></label>
 <div class=field><div class=label>Phone</div><input name=ph type=tel></div>
 <label for=li>LinkedIn URL</label><input id=li value="https://typed.by.me">
 <label for=t>Trap</label><input id=t class=h name=first_name autocomplete=given-name>
 <label for=pw>Password *</label><input id=pw type=password required>
 <label for=why>Why do you want to join us? *</label><textarea id=why required></textarea>
 <label for=c>Country</label><select id=c><option value="">Select…</option><option value=1>India</option><option value=2>USA</option></select>
 <fieldset id=rel><legend>Are you willing to relocate to Bangalore? *</legend>
  <label><input type=radio name=r value=y>Yes</label><label><input type=radio name=r value=n>No</label></fieldset>
 <label for=np>What is your notice period in the current company? *</label><input id=np required>
 <label for=yk>Years with Kubernetes? *</label><input id=yk required>
 <label>Resume/CV * <input type=file id=cv required></label>
 <label>Cover letter <input type=file id=cl></label>
 <label><input type=checkbox id=ok required> I agree to the terms *</label>
 <div><label id=wl>Preferred work mode</label><input id=wm role=combobox aria-labelledby=wl aria-expanded=false><ul id=opts role=listbox class=h>
   <li role=option>Hybrid work</li><li role=option>Hybrid</li><li role=option>Remote</li></ul></div>
 <my-box></my-box>
 <button id=go>Submit</button>
</form>
<iframe src="https://jobs.lever.co/embed" width=400 height=200></iframe>
<iframe src="https://ads.example.net/x" width=400 height=200></iframe>
<script nonce=a>
 window.sent = 0;
 form.addEventListener("submit", (e) => { e.preventDefault(); window.sent++; });
 wm.addEventListener("click", () => opts.classList.remove("h"));
 for (const o of opts.children) o.addEventListener("click", () => { wm.value = o.textContent; opts.classList.add("h"); });
 customElements.define("my-box", class extends HTMLElement { connectedCallback() {
   this.attachShadow({mode: "open"}).innerHTML = "<label for=sn>Last name</label><input id=sn>"; } });
 window.stolen = typeof jobifyCall + typeof jobifySay;
</script>"""
FRAME = "<!doctype html><label for=x>First name</label><input id=x>"


async def _chrome(pw):
    return await pw.chromium.launch(
        channel="chrome", headless=True, proxy={"server": "http://127.0.0.1:9"},
        ignore_default_args=["--disable-extensions", "--disable-component-extensions-with-background-pages"])


@pytest.mark.browser
async def test_a_real_form(session, tmp_path, monkeypatch):
    from playwright.async_api import async_playwright

    from jobapp.takeover import SITE_PORTAL, host_allowed

    monkeypatch.setattr(site_fill, "RESUME_SETTLE_S", 0.1)
    for e in list(session.scalars(select(AnswerEntry))):
        session.delete(e)
    for k, v in SAVED.items():
        session.add(AnswerEntry(label=k, answer=v, aliases=[], kind="text"))
    session.add(AnswerEntry(label="What is your notice period in your current company", answer="30 days", aliases=[]))
    session.commit()
    resume = tmp_path / "Resume.pdf"
    resume.write_bytes(b"%PDF-1.4 " + bytes(range(256)))

    async def serve(route):
        url = route.request.url
        if url.startswith("https://jobs.example.com/"):
            await route.fulfill(content_type="text/html", headers={"content-security-policy": CSP}, body=MAIN)
        else:
            await route.fulfill(content_type="text/html", body=FRAME)

    async with async_playwright() as pw:
        browser = await _chrome(pw)
        try:
            ctx = await browser.new_context(viewport={"width": 1200, "height": 900})
            await ctx.route("**/*", serve)
            page = await ctx.new_page()
            filler = SiteFiller(lambda: Session(session.get_bind()), company="Acme", email="me@example.com", resume=resume,
                                frame_ok=lambda u: host_allowed(SITE_PORTAL, u, {"jobs.example.com"}))
            await page.goto("https://jobs.example.com/1")
            await filler.attach(page)
            got = await filler.fill(page)

            value = lambda sel: page.locator(sel).input_value()  # noqa: E731
            assert await value("#n") == "Asha Rao"
            assert await value("[name=email]") == "me@example.com"
            assert await value("[name=ph]") == "9800000000"
            assert await value("#li") == "https://typed.by.me"  # typed by the owner: left alone
            assert await value("#t") == "" and await value("#pw") == "" and await value("#why") == ""
            assert await page.locator("#c").evaluate("e => e.selectedOptions[0].text") == "India"
            assert await page.locator("#rel input").first.is_checked()
            assert await value("#wm") == "Hybrid"
            assert await value("#sn") == "Rao"  # inside a shadow root
            assert await page.locator("#cv").evaluate("e => e.files[0].size") == resume.stat().st_size
            assert await page.locator("#cl").evaluate("e => e.files.length") == 0
            assert not await page.locator("#ok").is_checked()
            assert await page.evaluate("[window.sent, window.stolen]") == [0, "undefinedundefined"]
            lever = next(f for f in page.frames if "lever" in f.url)
            ads = next(f for f in page.frames if "ads" in f.url)
            assert await lever.locator("#x").input_value() == "Asha"
            assert await ads.locator("#x").input_value() == ""  # an unknown site inside the page gets nothing
            # red: password, why, Kubernetes, the terms box
            assert got["left"] == 4 and got["check"] >= 1, got
            assert "left for you in red" in got["text"]
            session.expire_all()
            assert [w.label for w in session.scalars(select(WantedAnswer))] == ["Years with Kubernetes?"]

            await page.locator("#yk").fill("2")
            await filler.fill(page)  # pressed again before saving: the answer is still known as the owner's
            assert (await filler.learn())["saved"] == 1
            session.expire_all()
            assert session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Years with Kubernetes?")).answer == "2"
            assert (await filler.fill(page))["filled"] == 0  # a second press changes nothing
            assert await value("#yk") == "2"

            # The bar: a real press works, a press made by the page's own script does not reach it.
            await page.goto("https://jobs.example.com/2")
            await page.wait_for_timeout(300)
            bar = page.locator("html > div").last
            box = await bar.bounding_box()
            assert box and box["width"] > 150 and box["y"] + box["height"] <= 900
            assert await bar.evaluate("e => e.shadowRoot") is None
            await page.mouse.click(box["x"] + 60, box["y"] + box["height"] - 25)
            for _ in range(60):
                await asyncio.sleep(0.1)
                if await value("#n"):
                    break
            assert await value("#n") == "Asha Rao"
        finally:
            await browser.close()


@pytest.mark.browser
async def test_sign_in_pages_are_left_alone(session):
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await _chrome(pw)
        try:
            page = await (await browser.new_context()).new_page()
            await page.route("**/*", lambda r: r.fulfill(content_type="text/html", body="<label>Email<input></label>"))
            await page.goto("https://accounts.google.com/signin")
            filler = SiteFiller(lambda: Session(session.get_bind()), company="A", email="me@example.com", resume=None,
                                frame_ok=lambda u: False)
            got = await filler.fill(page)
            assert got["filled"] == 0 and await page.locator("input").input_value() == ""
        finally:
            await browser.close()
