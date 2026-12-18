import base64
import email
import email.header
import email.policy
import json
import random
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp import mailer, push
from jobapp.gmail import GmailClient, GmailNotConnected
from jobapp.mailer import DEFAULT_FOLLOWUP, MailWorker, compose, queue_mail, render
from jobapp.models import AnswerEntry, AppSettings, Application, ApplicationEvent, Mail, Profile

MON = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)  # Monday 10:30 IST
SAT = datetime(2026, 12, 12, 5, 0, tzinfo=timezone.utc)
EVENING = datetime(2026, 12, 7, 14, 30, tzinfo=timezone.utc)  # 20:00 IST
PDF = b"%PDF-1.4 fake resume bytes \x00\x01\x02"
TEMPLATE = "Hello, I am applying for {role} at {company}. {unknown} Regards, {name}"
OWN = "me@example.com"


class FakeGmail:
    """A Gmail API over httpx.MockTransport; records sends, serves scripted threads."""

    def __init__(self):
        self.sent: list[dict] = []
        self.threads: dict[str, list[dict]] = {}
        self.send_status = 200
        self.counter = 0

    def handler(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        path = req.url.path
        if path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": OWN})
        if path.endswith("/messages/send"):
            body = json.loads(req.content)
            if self.send_status != 200:
                return httpx.Response(self.send_status, json={"error": {"message": "no"}})
            self.counter += 1
            raw = base64.urlsafe_b64decode(body["raw"] + "=" * (-len(body["raw"]) % 4))
            self.sent.append({"raw": raw, "threadId": body.get("threadId"), "msg": email.message_from_bytes(raw, policy=email.policy.default)})
            return httpx.Response(200, json={"id": f"g{self.counter}", "threadId": body.get("threadId") or f"t{self.counter}"})
        if "/threads/" in path:
            tid = path.rsplit("/", 1)[1]
            msgs = [{"snippet": m["snippet"], "internalDate": str(int(m["at"].timestamp() * 1000)),
                     "payload": {"headers": [{"name": "From", "value": m["from"]},
                                             {"name": "Message-ID", "value": m.get("mid", "<x@y>")}]}}
                    for m in self.threads.get(tid, [])]
            return httpx.Response(200, json={"messages": msgs})
        return httpx.Response(404)

    def client(self):
        return GmailClient("cid", lambda: "cs", lambda: "rt",
                           httpx.AsyncClient(transport=httpx.MockTransport(self.handler)))


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def world(session, engine, settings_factory, tmp_path, make_application, monkeypatch):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(PDF)
    settings = settings_factory(resume_path=resume)
    s = session.get(AppSettings, 1)
    s.mail_enabled, s.gmail_can_send = True, True
    for label, answer in (("First name", "Test"), ("Last name", "Owner")):
        entry = session.scalar(select(AnswerEntry).where(AnswerEntry.label == label))
        entry.answer = answer
    profile = Profile(name="P", email_template=TEMPLATE)
    session.add(profile)
    session.commit()
    pushes = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: pushes.append(a))

    class W:
        pass

    w = W()
    w.session, w.settings, w.profile, w.pushes, w.gmail, w.clock = session, settings, profile, pushes, FakeGmail(), Clock(MON)
    w.sleeps = []
    counter = iter(range(1, 1000))

    def app(emails=("rec@acme.test",), company="Acme", title="Data Scientist", status="applied"):
        a = make_application(status=status, company=company, title=title, profile=profile)
        a.job.emails = list(emails)
        session.commit()
        return a

    async def nosleep(s):
        w.sleeps.append(s)

    w.app = app
    w.worker = lambda **kw: MailWorker(lambda: Session(engine), w.gmail.client, settings=settings, clock=w.clock,
                                       sleep=kw.pop("sleep", nosleep), rng=random.Random(1), **kw)
    return w


def queued(w, app, source="owner"):
    mail = queue_mail(w.session, app, source)
    w.session.commit()
    return mail


def fresh(w, model, pk):
    w.session.expire_all()
    return w.session.get(model, pk)


def test_render_fills_placeholders_and_keeps_unknown(world):
    app = world.app()
    assert render("{role}|{company}|{name}|{other}", app.job, app, "Ann Lee") == "Data Scientist|Acme|Ann Lee|{other}"


def test_compose_has_from_name_subject_and_pdf_attachment(tmp_path):
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(PDF)
    msg = compose(to_addr="r@x.test", from_addr=OWN, name="Ann Lee", subject="Application: DS — Ann Lee",
                  body="hello", attachment=pdf)
    parsed = email.message_from_bytes(bytes(msg))  # the compat policy: the raw wire form
    assert "Ann Lee" in parsed["From"]
    assert OWN in parsed["From"] and parsed["To"] == "r@x.test"
    assert str(email.header.make_header(email.header.decode_header(parsed["Subject"]))) == "Application: DS — Ann Lee"
    parts = [p for p in parsed.walk() if p.get_filename()]
    assert len(parts) == 1 and parts[0].get_filename() == "cv.pdf"
    assert parts[0].get_payload(decode=True) == PDF


def test_queue_mail_skips_without_address_or_template(world):
    assert queue_mail(world.session, world.app(emails=()), "owner") is None
    app = world.app()
    world.profile.email_template = "  "
    world.session.commit()
    assert queue_mail(world.session, app, "owner") is None
    world.profile.email_template = TEMPLATE
    world.session.commit()
    world.session.get(AppSettings, 1).mail_enabled = False
    world.session.commit()
    assert queue_mail(world.session, app, "auto") is None  # master switch off: no auto mail
    assert queue_mail(world.session, app, "owner") is not None  # the owner's own click still queues


def test_queue_mail_dedupes_address_30_days_and_company_role(world):
    first = world.app(company="Acme", title="DS")
    assert queued(world, first, "auto") is not None
    assert queue_mail(world.session, first, "auto") is None  # the same application
    assert queue_mail(world.session, world.app(company="Other", title="ML"), "auto") is None  # same address
    other = world.app(emails=("b@acme.test",), company=" acme ", title="ds")
    assert queue_mail(world.session, other, "auto") is None  # same company and role
    diff = world.app(emails=("b@acme.test",), company="Acme", title="ML Engineer")
    assert queue_mail(world.session, diff, "auto") is not None
    old = world.session.scalar(select(Mail).where(Mail.application_id == first.id))
    old.queued_at = MON - timedelta(days=31)
    world.session.commit()
    other_co = world.app(company="Zed", title="Y")
    assert queue_mail(world.session, other_co, "auto") is not None  # 31 days: the address is free again


async def test_worker_sends_pending_in_window_only(world):
    mail = queued(world, world.app())
    for now in (SAT, EVENING):
        world.clock.now = now
        assert (await world.worker().run_once())["sent"] == 0
    assert world.gmail.sent == []
    world.clock.now = MON
    assert (await world.worker().run_once())["sent"] == 1
    sent = fresh(world, Mail, mail.id)
    assert sent.state == "sent" and sent.thread_id == "t1" and sent.followup_state == "due"
    assert sent.followup_due_at == MON + timedelta(days=4) and sent.message_id.startswith("<")
    msg = world.gmail.sent[0]["msg"]
    assert "Regards, Test Owner" in msg.get_body().get_content() and "{unknown}" in msg.get_body().get_content()
    assert [p.get_payload(decode=True) for p in msg.walk() if p.get_filename()] == [PDF]
    kinds = [e.kind for e in world.session.scalars(select(ApplicationEvent))]
    assert kinds == ["mail_sent"]


async def test_worker_respects_master_switch_and_pause(world):
    queued(world, world.app())
    s = world.session.get(AppSettings, 1)
    s.mail_enabled = False
    world.session.commit()
    assert await world.worker().run_once() == {"replies": 0, "cancelled": 0, "sent": 0, "followups": 0}
    s.mail_enabled, s.paused = True, True
    world.session.commit()
    assert (await world.worker().run_once())["sent"] == 0 and world.gmail.sent == []
    s.paused = False
    world.session.commit()
    assert (await world.worker().run_once())["sent"] == 1


async def sent_mail(world):
    mail = queued(world, world.app())
    await world.worker().run_once()
    return fresh(world, Mail, mail.id)


async def test_followup_sent_after_4_days_in_same_thread(world):
    mail = await sent_mail(world)
    world.clock.now = MON + timedelta(days=3)
    assert (await world.worker().run_once())["followups"] == 0
    world.clock.now = MON + timedelta(days=4)
    assert (await world.worker().run_once())["followups"] == 1
    req = world.gmail.sent[1]
    assert req["threadId"] == mail.thread_id
    assert req["msg"]["In-Reply-To"] == mail.message_id
    assert req["msg"]["Subject"].startswith("Re: ")
    assert not [p for p in req["msg"].walk() if p.get_filename()]
    assert "Test Owner" in req["msg"].get_body().get_content()
    after = fresh(world, Mail, mail.id)
    assert after.followup_state == "sent" and after.followup_sent_at == world.clock.now
    assert "followed_up" in [e.kind for e in world.session.scalars(select(ApplicationEvent))]
    assert (await world.worker().run_once())["followups"] == 0  # only one follow-up, ever


async def test_reply_before_followup_cancels_it(world):
    mail = await sent_mail(world)
    world.gmail.threads[mail.thread_id] = [
        {"from": f"Test Owner <{OWN}>", "snippet": "hello", "at": MON},
        {"from": "Rec <rec@acme.test>", "snippet": "Thanks &amp; call me", "at": MON + timedelta(hours=5)}]
    world.clock.now = MON + timedelta(days=4)
    stats = await world.worker().run_once()
    assert stats["replies"] == 1 and stats["followups"] == 0
    m = fresh(world, Mail, mail.id)
    assert (m.state, m.followup_state, m.reply_snippet) == ("replied", "cancelled", "Thanks & call me")
    assert [e.kind for e in world.session.scalars(select(ApplicationEvent))][-1] == "replied"


async def test_own_messages_are_not_replies(world):
    mail = await sent_mail(world)
    world.gmail.threads[mail.thread_id] = [{"from": f"Test Owner <{OWN.upper()}>", "snippet": "me", "at": MON}]
    assert (await world.worker().run_once())["replies"] == 0
    assert fresh(world, Mail, mail.id).state == "sent"


async def test_interview_status_cancels_followup(world):
    mail = await sent_mail(world)
    world.session.get(Application, mail.application_id).status = "interview"
    world.session.commit()
    world.clock.now = MON + timedelta(days=5)
    stats = await world.worker().run_once()
    assert stats["cancelled"] == 1 and stats["followups"] == 0
    assert fresh(world, Mail, mail.id).followup_state == "cancelled"


async def test_cap_counts_followups_and_survives_new_worker(world):
    world.session.get(AppSettings, 1).daily_mail_cap = 2
    world.session.commit()
    first = await sent_mail(world)
    second = queued(world, world.app(emails=("b@x.test",), company="B"))
    third = queued(world, world.app(emails=("c@x.test",), company="C"))
    await world.worker().run_once()  # sends the second: the cap of 2 is reached
    assert len(world.gmail.sent) == 2
    assert fresh(world, Mail, third.id).state == "pending"
    await world.worker().run_once()  # a brand-new worker reads the count from the DB
    assert len(world.gmail.sent) == 2
    # next day: the third goes out, then a follow-up counts against that day's cap too
    world.clock.now = MON + timedelta(days=1)
    await world.worker().run_once()
    assert fresh(world, Mail, third.id).state == "sent" and len(world.gmail.sent) == 3
    world.clock.now = MON + timedelta(days=4)
    await world.worker().run_once()
    followups = [m for m in world.session.scalars(select(Mail)) if m.followup_state == "sent"]
    assert len(followups) == 2  # cap 2 per day: Friday: both due follow-ups go out
    assert first.id and second.id


async def test_gmail_not_connected_leaves_mail_pending(world):
    mail = queued(world, world.app())

    def factory():
        raise GmailNotConnected("no")

    worker = MailWorker(lambda: Session(world.session.get_bind()), factory, settings=world.settings,
                        clock=world.clock, sleep=lambda s: None, rng=random.Random(1))
    await worker.run_once()
    m = fresh(world, Mail, mail.id)
    assert m.state == "pending" and m.error == ""


async def test_send_403_marks_gmail_cannot_send(world):
    mail = queued(world, world.app())
    world.gmail.send_status = 403
    await world.worker().run_once()
    assert fresh(world, Mail, mail.id).state == "pending"
    assert fresh(world, AppSettings, 1).gmail_can_send is False


async def test_pause_stops_sending_between_mails(world):
    a = queued(world, world.app())
    b = queued(world, world.app(emails=("b@x.test",), company="B"))

    async def pause_after_first(_):
        s = Session(world.session.get_bind())
        s.get(AppSettings, 1).paused = True
        s.commit()
        s.close()

    await world.worker(sleep=pause_after_first).run_once()
    assert len(world.gmail.sent) == 1
    assert fresh(world, Mail, a.id).state == "sent" and fresh(world, Mail, b.id).state == "pending"


async def test_reply_sends_push_reply(world):
    mail = await sent_mail(world)
    world.gmail.threads[mail.thread_id] = [{"from": "rec@acme.test", "snippet": "hi", "at": MON}]
    await world.worker().run_once()
    assert world.pushes == [("reply", "Recruiter replied", "Acme - Data Scientist", "/tracker/mail")]


async def test_blank_owner_name_sends_nothing(world):
    mail = queued(world, world.app())
    entry = world.session.scalar(select(AnswerEntry).where(AnswerEntry.label == "Last name"))
    entry.answer = ""
    world.session.commit()
    await world.worker().run_once()
    m = fresh(world, Mail, mail.id)
    assert m.state == "pending" and "name" in m.error and world.gmail.sent == []


def test_default_followup_has_placeholders():
    assert "{role}" in DEFAULT_FOLLOWUP and "{company}" in DEFAULT_FOLLOWUP and "{name}" in DEFAULT_FOLLOWUP


async def test_bounce_is_not_a_reply(world):
    mail = await sent_mail(world)
    world.gmail.threads[mail.thread_id] = [
        {"from": "Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "snippet": "not found", "at": MON}]
    stats = await world.worker().run_once()
    assert stats["replies"] == 0 and world.pushes == []
    m = fresh(world, Mail, mail.id)
    assert (m.state, m.followup_state, m.error) == ("failed", "cancelled", mailer.BOUNCED)
    assert mailer.bucket(m) == "problem"
    assert [e.kind for e in world.session.scalars(select(ApplicationEvent))][-1] == "mail_failed"
    postmaster = await sent_mail_again(world)
    world.gmail.threads[postmaster.thread_id] = [{"from": "postmaster@x.test", "snippet": "x", "at": MON}]
    await world.worker().run_once()
    assert fresh(world, Mail, postmaster.id).state == "failed"


async def sent_mail_again(world):
    mail = queued(world, world.app(emails=("z@x.test",), company="Z"))
    await world.worker().run_once()
    return fresh(world, Mail, mail.id)


@pytest.mark.parametrize("status,state,error", [(400, "failed", True), (500, "pending", True),
                                               (408, "pending", True), (429, "pending", True)])
async def test_gmail_error_statuses(world, status, state, error):
    a = queued(world, world.app())
    b = queued(world, world.app(emails=("b@x.test",), company="B"))
    world.gmail.send_status = status
    await world.worker().run_once()
    ma, mb = fresh(world, Mail, a.id), fresh(world, Mail, b.id)
    assert ma.state == state and bool(ma.error) == error and ma.send_started_at is None
    if status == 429:
        assert mb.state == "pending" and mb.error == ""  # the pass stopped after the first 429
    if state == "pending":
        world.gmail.send_status = 200
        await world.worker().run_once()
        assert fresh(world, Mail, a.id).state == "sent"  # retried next pass


async def test_401_leaves_mail_pending(world):
    mail = queued(world, world.app())
    world.gmail.send_status = 401
    await world.worker().run_once()
    m = fresh(world, Mail, mail.id)
    assert m.state == "pending" and m.error == "" and m.send_started_at is None


def test_render_matched_skills(world):
    app = world.app()
    app.matched_keywords = ["python", "sql"]
    assert render("Skills: {matched_skills}", app.job, app, "N") == "Skills: python, sql"
    app.matched_keywords = []
    assert render("Skills: {matched_skills}", app.job, app, "N") == "Skills: "


async def test_interrupted_send_is_parked_not_resent(world):
    mail = queued(world, world.app())
    mail.send_started_at = MON
    world.session.commit()
    await world.worker().run_once()
    m = fresh(world, Mail, mail.id)
    assert (m.state, m.error) == ("failed", mailer.MAYBE_SENT) and world.gmail.sent == []
    assert mailer.bucket(m) == "problem"


async def test_interrupted_followup_is_parked_not_resent(world):
    mail = await sent_mail(world)
    mail.followup_started_at = MON + timedelta(days=4)
    world.session.commit()
    world.clock.now = MON + timedelta(days=4)
    await world.worker().run_once()
    m = fresh(world, Mail, mail.id)
    assert (m.followup_state, m.error) == ("cancelled", mailer.MAYBE_SENT) and len(world.gmail.sent) == 1
    assert mailer.bucket(m) == "problem"


async def test_an_owner_composed_mail_goes_out_as_written_and_applies_a_post(world):
    a = world.app(status="matched")
    world.session.add(Mail(application_id=a.id, to_addr="rec@acme.test", source="owner", state="pending",
                           subject="Application for ML Engineer", body="Hello,\n\nPlease find my resume attached.\nCurrent CTC: 23\n\nRegards,\nTest Owner"))
    world.session.commit()
    assert (await world.worker().run_once())["sent"] == 1
    msg = world.gmail.sent[0]["msg"]
    assert msg["Subject"] == "Application for ML Engineer"
    assert "Current CTC: 23" in msg.get_body().get_content()
    assert [p.get_payload(decode=True) for p in msg.walk() if p.get_filename()] == [PDF]  # the resume, byte for byte
    assert fresh(world, Application, a.id).status == "applied"  # the post asked for an email: that's the application


async def test_an_owner_composed_mail_goes_now_even_with_automatic_emails_off_and_out_of_hours(world):
    s = world.session.get(AppSettings, 1)
    s.mail_enabled, s.paused = False, True
    world.clock.now = MON.replace(hour=23)
    a = world.app(status="matched")
    auto = world.app(status="applied")
    world.session.add_all([
        Mail(application_id=a.id, to_addr="rec@acme.test", source="owner", state="pending", subject="Application",
             body="Hello, please find my resume attached.\n\nRegards,\nTest Owner"),
        Mail(application_id=auto.id, to_addr="hr@acme.test", source="auto", state="pending", subject="x", body=""),
    ])
    world.session.commit()
    assert (await world.worker().run_once())["sent"] == 1  # the owner's, not the automatic one
    assert [m["msg"]["To"] for m in world.gmail.sent] == ["rec@acme.test"]
    assert world.session.scalar(select(Mail.state).where(Mail.application_id == auto.id)) == "pending"


async def test_nudge_from_a_worker_thread_runs_a_pass():
    """The Send endpoint is sync, so FastAPI calls nudge() from a thread with no event loop."""
    import asyncio

    worker = MailWorker(lambda: None, lambda: None, sleep=lambda s: asyncio.sleep(3600))
    calls = []
    second = asyncio.Event()

    async def run_once():
        calls.append(1)
        if len(calls) == 2:
            second.set()

    worker.run_once = run_once
    worker.start()
    try:
        await asyncio.sleep(0)  # the loop's own first pass, then it sleeps
        await asyncio.to_thread(worker.nudge)
        await asyncio.wait_for(second.wait(), 2)
    finally:
        await worker.stop()
