"""The adapters' take-over wiring over fakes: the page is handed over at the stuck step, and "I'm done"
re-reads it (confirmation = applied; a stuck question resumes once; a failure is only checked)."""
from types import SimpleNamespace

import pytest

from jobapp.answers import AnswerBank
from jobapp.portals.base import ApplyResult, PortalChallenge, PortalNeedsLogin
from jobapp.portals.linkedin import adapter as li_adapter
from jobapp.portals.linkedin.adapter import LinkedInAdapter
from jobapp.portals.naukri import adapter as nk_adapter
from jobapp.portals.naukri.adapter import NaukriAdapter


class StubSession:
    """Stands in for TakeoverSession: hands over once, then answers `outcome`."""

    page_closed = False

    def __init__(self, outcome="done"):
        self.outcome, self.handed, self.watched, self.resumed = outcome, 0, [], False

    def watch(self, tm):
        self.watched.append(tm)

    def after_handover(self, fn):
        pass

    async def hand_over(self, page):
        if self.resumed or self.handed:
            return "guard"
        self.handed += 1
        self.resumed = self.outcome == "done"
        return self.outcome


class Page:
    def __init__(self):
        self.url, self.closed = "https://www.naukri.com/job-listings-x-1", False

    def on(self, *a):
        pass

    def locator(self, *a):
        return None

    async def add_locator_handler(self, *a):
        pass

    def remove_listener(self, *a):
        pass

    async def close(self):
        self.closed = True

    async def screenshot(self, **kw):
        return None

    async def goto(self, *a, **k):
        pass


class Browser:
    def __init__(self, page):
        self.page = page

    async def context(self, portal):
        page = self.page

        async def new_page():
            return page

        return SimpleNamespace(new_page=new_page)


JOB = SimpleNamespace(portal_job_id="1", url="https://www.linkedin.com/jobs/view/1", company="Acme",
                      external_url="https://www.linkedin.com/jobs/view/1")


async def test_naukri_needs_answer_hands_over_then_resumes_the_chatbot_once(monkeypatch):
    a = NaukriAdapter(Browser(Page()))

    async def stuck(self, page, job, bank, traffic):
        return ApplyResult("needs_answer")

    async def resumed(cb, bank, delay):
        return ApplyResult("applied")

    async def not_confirmed(self):
        return "none"

    monkeypatch.setattr(NaukriAdapter, "_apply_on", stuck)
    monkeypatch.setattr(nk_adapter, "run_chatbot", resumed)
    monkeypatch.setattr(nk_adapter.PlaywrightChatbotPage, "outcome", not_confirmed)
    sess = StubSession("done")
    result = await a.apply(JOB, AnswerBank([]), takeover=sess)
    assert result.outcome == "applied" and sess.handed == 1 and sess.watched


async def test_naukri_done_on_a_confirmation_is_applied_without_resuming(monkeypatch):
    a = NaukriAdapter(Browser(Page()))

    async def stuck(self, page, job, bank, traffic):
        return ApplyResult("needs_answer")

    async def confirmed(self):
        return "applied"

    async def never(cb, bank, delay):
        raise AssertionError("must not resume on a confirmation")

    monkeypatch.setattr(NaukriAdapter, "_apply_on", stuck)
    monkeypatch.setattr(nk_adapter, "run_chatbot", never)
    monkeypatch.setattr(nk_adapter.PlaywrightChatbotPage, "outcome", confirmed)
    assert (await a.apply(JOB, AnswerBank([]), takeover=StubSession())).outcome == "applied"


async def test_naukri_cancel_returns_needs_answer_and_no_takeover_is_unchanged(monkeypatch):
    a = NaukriAdapter(Browser(Page()))

    async def stuck(self, page, job, bank, traffic):
        return ApplyResult("needs_answer")

    monkeypatch.setattr(NaukriAdapter, "_apply_on", stuck)
    assert (await a.apply(JOB, AnswerBank([]), takeover=StubSession("cancel"))).outcome == "needs_answer"
    sess = StubSession()
    assert (await a.apply(JOB, AnswerBank([]))).outcome == "needs_answer" and sess.handed == 0


async def test_linkedin_failure_outside_the_dialog_is_handed_over_and_checked_for_a_sent_message(monkeypatch, settings):
    page = Page()
    page.url = "https://www.linkedin.com/jobs/view/1"
    a = LinkedInAdapter(Browser(page), settings)
    calls = {}

    async def apply_on_page(page_, bank, resume, company, takeover=None):
        calls["takeover"] = takeover
        return ApplyResult("failed", reason="Easy Apply dialog did not open")

    async def sent(page_):
        return True

    monkeypatch.setattr(li_adapter.easy_apply, "apply_on_page", apply_on_page)
    monkeypatch.setattr(li_adapter.easy_apply, "is_sent", sent)
    sess = StubSession()
    result = await a.apply(JOB, AnswerBank([]), takeover=sess)
    assert result.outcome == "applied" and calls["takeover"] is sess and sess.handed == 1 and page.closed


async def test_linkedin_unconfirmed_submit_is_never_handed_over(monkeypatch, settings):
    from jobapp.portals.base import SUBMIT_UNCONFIRMED

    page = Page()
    a = LinkedInAdapter(Browser(page), settings)

    async def apply_on_page(*a_, **k):
        return ApplyResult("failed", reason=SUBMIT_UNCONFIRMED)

    monkeypatch.setattr(li_adapter.easy_apply, "apply_on_page", apply_on_page)
    sess = StubSession()
    result = await a.apply(JOB, AnswerBank([]), takeover=sess)
    assert result.reason == SUBMIT_UNCONFIRMED and sess.handed == 0


async def test_naukri_challenge_is_handed_over_in_a_takeover_and_still_raises_without_one(monkeypatch):
    a = NaukriAdapter(Browser(Page()))

    async def challenge(self, page, job, bank, traffic):
        raise PortalChallenge("Naukri challenge (CAPTCHA or OTP) needs the owner")

    async def not_confirmed(self):
        return "none"

    monkeypatch.setattr(NaukriAdapter, "_apply_on", challenge)
    monkeypatch.setattr(nk_adapter.PlaywrightChatbotPage, "outcome", not_confirmed)
    with pytest.raises(PortalNeedsLogin):
        await a.apply(JOB, AnswerBank([]))
    sess = StubSession("done")
    result = await a.apply(JOB, AnswerBank([]), takeover=sess)
    # solved by hand but never confirmed: automation does not resume; the owner gets a note
    assert result.outcome == "needs_answer" and "no confirmation" in result.reason and sess.handed == 1
    confirmed = StubSession("done")

    async def yes(self):
        return "applied"

    monkeypatch.setattr(nk_adapter.PlaywrightChatbotPage, "outcome", yes)
    assert (await a.apply(JOB, AnswerBank([]), takeover=confirmed)).outcome == "applied"


async def test_linkedin_challenge_is_handed_over_in_a_takeover(monkeypatch, settings):
    from jobapp.portals.linkedin import easy_apply

    page = Page()
    page.url = "https://www.linkedin.com/checkpoint/challenge/1"
    a = LinkedInAdapter(Browser(page), settings)

    async def challenge(*args, **kw):
        raise PortalChallenge("x")

    async def sent(page_):
        return False

    monkeypatch.setattr(easy_apply, "_apply_on_page", challenge)
    monkeypatch.setattr(easy_apply, "is_sent", sent)
    with pytest.raises(PortalNeedsLogin):
        await a.apply(JOB, AnswerBank([]))
    sess = StubSession("done")
    result = await a.apply(JOB, AnswerBank([]), takeover=sess)
    assert result.outcome == "needs_answer" and sess.handed == 1 and page.closed
