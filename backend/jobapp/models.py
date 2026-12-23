from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, ForeignKey, Index, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .db import Base, UTCDateTime
from .timeutil import now_utc

if TYPE_CHECKING:
    from .matching import ProfileSpec

APPLICATION_STATUSES = (
    "matched", "needs_answer", "queued", "applying", "applied",
    "failed", "skipped", "interview", "rejected", "offer", "takeover_queued", "takeover",
)
# Portals with PortalSettings (pacing). linkedin is also a discovery source (SOURCE_PORTALS), on its own
# Apify schedule: its apply settings never move it onto the browser scan loop.
PORTALS = ("naukri", "workday", "linkedin", "greenhouse", "instahyre")
# Apify-backed discovery sources: own PortalState only, no apply caps or pacing fields.
SOURCE_PORTALS = ("linkedin", "careers", "linkedin_posts", "indeed")
# Portals whose auto-apply never follows the profile's overall switch: the owner turns them on.
OFF_UNTIL_SET = ("greenhouse", "instahyre")


def _tstamp(**kw):
    return mapped_column(UTCDateTime(), **kw)


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    block_words: Mapped[list[str]] = mapped_column(JSON, default=list)
    locations: Mapped[list[str]] = mapped_column(JSON, default=list)
    work_modes: Mapped[list[str]] = mapped_column(JSON, default=list)
    job_types: Mapped[list[str]] = mapped_column(JSON, default=list)
    company_types: Mapped[list[str]] = mapped_column(JSON, default=list)
    skip_companies: Mapped[list[str]] = mapped_column(JSON, default=list)
    exp_min: Mapped[int | None] = mapped_column(default=None)
    exp_max: Mapped[int | None] = mapped_column(default=None)
    posted_within_days: Mapped[int] = mapped_column(default=3)
    min_score: Mapped[int] = mapped_column(default=40)
    min_ctc_lpa: Mapped[int | None] = mapped_column(default=None)
    auto_apply: Mapped[bool] = mapped_column(default=False)
    portal_auto_apply: Mapped[dict] = mapped_column(JSON, default=lambda: {"workday": False, "greenhouse": False, "instahyre": False})
    email_template: Mapped[str] = mapped_column(default="")
    archived: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = _tstamp(default=now_utc)

    def auto_apply_for(self, portal: str) -> bool:
        override = (self.portal_auto_apply or {}).get(portal)
        if override is None and portal in OFF_UNTIL_SET:
            return False  # Greenhouse starts in Review even for profiles from before it existed
        return bool(self.auto_apply if override is None else override)

    def to_spec(self) -> "ProfileSpec":
        from .matching import ProfileSpec

        return ProfileSpec(
            id=self.id,
            name=self.name,
            keywords=tuple(self.keywords or ()),
            block_words=tuple(self.block_words or ()),
            locations=tuple(self.locations or ()),
            work_modes=tuple(self.work_modes or ()),
            job_types=tuple(self.job_types or ()),
            company_types=tuple(self.company_types or ()),
            skip_companies=tuple(self.skip_companies or ()),
            exp_min=self.exp_min,
            exp_max=self.exp_max,
            posted_within_days=self.posted_within_days,
            min_score=self.min_score,
            min_ctc_lpa=self.min_ctc_lpa,
        )


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("portal", "portal_job_id"),
        Index("ix_jobs_dedupe_key", "dedupe_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portal: Mapped[str]
    portal_job_id: Mapped[str]
    title: Mapped[str]
    company: Mapped[str]
    url: Mapped[str]
    location_text: Mapped[str] = mapped_column(default="")
    salary_text: Mapped[str] = mapped_column(default="")
    description: Mapped[str] = mapped_column(default="")
    work_mode: Mapped[str | None] = mapped_column(default=None)
    job_type: Mapped[str | None] = mapped_column(default=None)
    company_type: Mapped[str | None] = mapped_column(default=None)
    exp_min: Mapped[int | None] = mapped_column(default=None)
    exp_max: Mapped[int | None] = mapped_column(default=None)
    posted_at: Mapped[datetime | None] = _tstamp(default=None)
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    emails: Mapped[list[str]] = mapped_column(JSON, default=list)
    external_url: Mapped[str | None] = mapped_column(default=None)
    external_kind: Mapped[str | None] = mapped_column(default=None)  # "workday" | "greenhouse" | "other"
    # When the daily LinkedIn Apply-link check last opened this job's page (None: not yet checked).
    link_checked_at: Mapped[datetime | None] = _tstamp(default=None)
    invite_kind: Mapped[str | None] = mapped_column(default=None)  # "direct" | "form" | "mail"
    invite_source: Mapped[str | None] = mapped_column(default=None)
    invite_form_url: Mapped[str | None] = mapped_column(default=None)
    invite_message: Mapped[str] = mapped_column(default="")
    invite_reply_to: Mapped[str | None] = mapped_column(default=None)
    invite_mail_id: Mapped[str | None] = mapped_column(default=None)
    # "search" | "invite" | "reco_*" (a Naukri Recommended Jobs tab); NULL on rows stored before it existed = search
    found_via: Mapped[str | None] = mapped_column(default=None)
    duplicate_of_id: Mapped[int | None] = mapped_column(default=None)  # the same job on another site, already acted on
    dedupe_key: Mapped[str]
    first_seen_at: Mapped[datetime] = _tstamp(default=now_utc)

    application: Mapped["Application | None"] = relationship(back_populates="job", uselist=False)


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), unique=True)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("profiles.id"), default=None)
    score: Mapped[int] = mapped_column(default=0)
    matched_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(default="matched")
    pending_questions: Mapped[list[dict]] = mapped_column(JSON, default=list)
    priority: Mapped[bool] = mapped_column(default=False)
    last_error: Mapped[str] = mapped_column(default="")
    screenshot_path: Mapped[str | None] = mapped_column(default=None)
    # A temporary failure is retried quietly: how many times so far, and not before when (UTC).
    auto_retries: Mapped[int] = mapped_column(default=0, server_default="0")
    retry_at: Mapped[datetime | None] = _tstamp(default=None)
    interview_at: Mapped[datetime | None] = _tstamp(default=None)  # UTC; the owner enters it in local time
    interview_note: Mapped[str | None] = mapped_column(default=None)
    # Saved by the owner to apply to later, by hand, on the company's site (Review › Saved, v1.14.0).
    saved_at: Mapped[datetime | None] = _tstamp(default=None)
    created_at: Mapped[datetime] = _tstamp(default=now_utc)
    updated_at: Mapped[datetime] = _tstamp(default=now_utc, onupdate=now_utc)

    job: Mapped[Job] = relationship(back_populates="application")
    profile: Mapped["Profile | None"] = relationship()
    mail: Mapped["Mail | None"] = relationship(back_populates="application", uselist=False)
    events: Mapped[list["ApplicationEvent"]] = relationship(
        back_populates="application", order_by="ApplicationEvent.at"
    )


class ApplicationEvent(Base):
    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    kind: Mapped[str]
    source: Mapped[str]
    detail: Mapped[str] = mapped_column(default="")
    at: Mapped[datetime] = _tstamp(default=now_utc)

    application: Mapped[Application] = relationship(back_populates="events")


class Mail(Base):
    """The recruiter email for one application, its single follow-up and the reply, if any."""
    __tablename__ = "mails"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), unique=True)
    to_addr: Mapped[str]
    subject: Mapped[str] = mapped_column(default="")
    body: Mapped[str] = mapped_column(default="")  # the owner's own (AI-drafted, owner-edited) mail; "" = the profile template
    state: Mapped[str] = mapped_column(default="pending")  # pending | sent | replied | failed | skipped
    source: Mapped[str] = mapped_column(default="auto")  # auto | owner
    gmail_id: Mapped[str | None] = mapped_column(default=None)
    thread_id: Mapped[str | None] = mapped_column(default=None)
    message_id: Mapped[str | None] = mapped_column(default=None)  # RFC Message-ID of the first mail
    queued_at: Mapped[datetime] = _tstamp(default=now_utc)
    sent_at: Mapped[datetime | None] = _tstamp(default=None)
    # Committed just before the Gmail call: set without a result means a crash may have sent it.
    send_started_at: Mapped[datetime | None] = _tstamp(default=None)
    followup_started_at: Mapped[datetime | None] = _tstamp(default=None)
    followup_due_at: Mapped[datetime | None] = _tstamp(default=None)
    followup_sent_at: Mapped[datetime | None] = _tstamp(default=None)
    followup_state: Mapped[str] = mapped_column(default="none")  # none | due | sent | cancelled
    replied_at: Mapped[datetime | None] = _tstamp(default=None)
    reply_snippet: Mapped[str | None] = mapped_column(default=None)
    error: Mapped[str] = mapped_column(default="")

    application: Mapped[Application] = relationship(back_populates="mail")


class PortalSettings(Base):
    __tablename__ = "portal_settings"

    portal: Mapped[str] = mapped_column(primary_key=True)
    scan_min_minutes: Mapped[int] = mapped_column(default=15)
    scan_max_minutes: Mapped[int] = mapped_column(default=25)
    gap_min_seconds: Mapped[int] = mapped_column(default=45)
    gap_max_seconds: Mapped[int] = mapped_column(default=180)
    daily_apply_cap: Mapped[int] = mapped_column(default=25)
    # LinkedIn only: how many job pages the Apply-link check may open per local day.
    linkcheck_daily_cap: Mapped[int] = mapped_column(default=20)
    active_start: Mapped[str] = mapped_column(default="09:00")
    active_end: Mapped[str] = mapped_column(default="21:00")


class PortalState(Base):
    __tablename__ = "portal_state"

    portal: Mapped[str] = mapped_column(primary_key=True)
    health: Mapped[str] = mapped_column(default="ok")  # ok | needs_login | needs_token | error | offline
    last_error: Mapped[str] = mapped_column(default="")
    last_scan_at: Mapped[datetime | None] = _tstamp(default=None)
    next_scan_at: Mapped[datetime | None] = _tstamp(default=None)
    next_apply_at: Mapped[datetime | None] = _tstamp(default=None)
    # When the next scan should read the Naukri Recommended Jobs tabs (None: the next scan).
    reco_next_at: Mapped[datetime | None] = _tstamp(default=None)
    last_stats: Mapped[dict] = mapped_column(JSON, default=dict)
    # Per-source pause: stops this portal's scans and applies; the global pause still overrides.
    paused: Mapped[bool] = mapped_column(default=False)
    # Last "found plenty, matched nothing" push (funnel.notify_if_stuck): at most one a day.
    stuck_notified_at: Mapped[datetime | None] = _tstamp(default=None)


class ScanLog(Base):
    """One row per scan that ran (stats as run_scan returned them); pruned to 30 days."""
    __tablename__ = "scan_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    portal: Mapped[str]
    at: Mapped[datetime] = _tstamp(default=now_utc, index=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)


class AppSettings(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    paused: Mapped[bool] = mapped_column(default=False)
    daily_mail_cap: Mapped[int] = mapped_column(default=15)
    tailor_enabled: Mapped[bool] = mapped_column(default=False)
    # Overall monthly Apify spend ceiling in USD (the plan limit is 5).
    apify_cap_usd: Mapped[float] = mapped_column(default=4.50)
    owner_name: Mapped[str] = mapped_column(default="")
    # AI resume tailoring: the provider/model choice (the key itself lives in Keychain as `ai_key`).
    ai_provider: Mapped[str | None] = mapped_column(default=None)
    ai_model: Mapped[str | None] = mapped_column(default=None)
    ai_use_local: Mapped[bool] = mapped_column(default=False)  # Local (Ollama on this Mac) instead of the online provider
    ai_local_model: Mapped[str | None] = mapped_column(default=None)
    tailor_prompt: Mapped[str | None] = mapped_column(default=None)  # None = DEFAULT_TAILOR_PROMPT
    # A second folder (iCloud Drive, OneDrive, a USB drive) each daily backup is copied to; None = this computer only.
    backup_folder: Mapped[str | None] = mapped_column(default=None)
    # Highest resume version number ever issued: numbers are never reused after a delete.
    last_version_number: Mapped[int] = mapped_column(default=0)
    # Recruiter mail: the master switch (off until the owner has checked the templates), the days to wait
    # before the one follow-up, its template (None = DEFAULT_FOLLOWUP) and whether Gmail granted gmail.send.
    mail_enabled: Mapped[bool] = mapped_column(default=False)
    followup_days: Mapped[int] = mapped_column(default=4)
    followup_template: Mapped[str | None] = mapped_column(default=None)
    gmail_can_send: Mapped[bool] = mapped_column(default=False)


class ResumeVersion(Base):
    """A numbered resume. v1 is the uploaded original (content_json None); the rest are AI-tailored."""
    __tablename__ = "resume_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(unique=True)
    label: Mapped[str | None] = mapped_column(default=None)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"), default=None)
    created_at: Mapped[datetime] = _tstamp(default=now_utc)
    provider: Mapped[str | None] = mapped_column(default=None)
    model: Mapped[str | None] = mapped_column(default=None)
    prompt: Mapped[str | None] = mapped_column(default=None)
    content_json: Mapped[dict | None] = mapped_column(JSON, default=None)
    pdf_path: Mapped[str]
    is_default: Mapped[bool] = mapped_column(default=False)


class ApifyUsage(Base):
    """The app's own Apify spend: items x per-item price, per UTC month and source."""
    __tablename__ = "apify_usage"

    month: Mapped[str] = mapped_column(primary_key=True)  # YYYY-MM (UTC)
    source: Mapped[str] = mapped_column(primary_key=True)
    items: Mapped[int] = mapped_column(default=0)
    usd: Mapped[float] = mapped_column(default=0.0)


class AnswerEntry(Base):
    __tablename__ = "answer_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str]
    answer: Mapped[str] = mapped_column(default="")
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    kind: Mapped[str] = mapped_column(default="text")  # text | number | yes_no | choice | date | month | year
    sensitive: Mapped[bool] = mapped_column(default=False)
    usage_count: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime] = _tstamp(default=now_utc, onupdate=now_utc)


class PortalMessage(Base):
    """A recruiter's message in a job site's own inbox (Instahyre's Inbox, v1.12.0): shown on Home while new and
    on its job's page. Read only: the app never replies. state: new -> done (the owner tapped Done)."""
    __tablename__ = "portal_messages"
    __table_args__ = (UniqueConstraint("portal", "message_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    portal: Mapped[str]
    message_id: Mapped[str]
    conv_id: Mapped[str]
    # The conversation's latest message as the inbox list showed it: unchanged means nothing new to read.
    conv_key: Mapped[str] = mapped_column(default="")
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"), default=None)
    job_ref: Mapped[str] = mapped_column(default="")  # the site's own job id
    company: Mapped[str] = mapped_column(default="")
    job_title: Mapped[str] = mapped_column(default="")
    sender: Mapped[str] = mapped_column(default="")
    subject: Mapped[str] = mapped_column(default="")
    text: Mapped[str] = mapped_column(default="")
    links: Mapped[list[dict]] = mapped_column(JSON, default=list)  # [{"text", "url"}], http(s) only
    url: Mapped[str] = mapped_column(default="")  # the conversation on the site
    state: Mapped[str] = mapped_column(default="new")
    sent_at: Mapped[datetime | None] = _tstamp(default=None)
    created_at: Mapped[datetime] = _tstamp(default=now_utc)

    application: Mapped["Application | None"] = relationship()


class MailSignal(Base):
    """One Gmail message the inbox sorter read. kind: interview | assessment | rejection | offer for a
    message about an application (state new → accepted / dismissed); anything else is kept as "ignored"
    so it is never read again."""
    __tablename__ = "mail_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    gmail_id: Mapped[str] = mapped_column(unique=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"), default=None)
    kind: Mapped[str] = mapped_column(default="other")
    state: Mapped[str] = mapped_column(default="ignored")
    sender: Mapped[str] = mapped_column(default="")
    subject: Mapped[str] = mapped_column(default="")
    evidence: Mapped[str] = mapped_column(default="")  # the email's own words that decided the kind
    # kind "outreach" (v1.7.0): a recruiter offering a role at a company with no application yet
    company: Mapped[str] = mapped_column(default="")
    role: Mapped[str] = mapped_column(default="")
    outreach_checked: Mapped[bool | None] = mapped_column(default=None)  # NULL: read before v1.7.0, check once
    received_at: Mapped[datetime | None] = _tstamp(default=None)
    created_at: Mapped[datetime] = _tstamp(default=now_utc)

    application: Mapped["Application | None"] = relationship()


class AnswerPairDismissal(Base):
    """Two bank entries the owner said are NOT the same question: never suggested for merging again."""
    __tablename__ = "answer_pair_dismissals"
    __table_args__ = (UniqueConstraint("a_id", "b_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    a_id: Mapped[int]  # the smaller entry id
    b_id: Mapped[int]


# (label, aliases, kind, sensitive); seeded blank so the owner fills them in.
ANSWER_SEED = (
    ("Notice period", ["notice period", "how soon can you join", "joining time"], "text", False),
    ("Current CTC", ["current ctc", "current salary", "present ctc", "current annual ctc"], "number", True),
    ("Expected CTC", ["expected ctc", "expected salary", "expected annual ctc"], "number", True),
    ("Total experience (years)", ["total experience", "total years of experience"], "number", False),
    ("Willing to relocate", ["relocate", "relocation"], "yes_no", False),
    ("Authorised to work in India",
     ["authorized to work in india", "authorised to work in india", "work authorization in india",
      "work authorisation in india"], "yes_no", False),
    ("Current location", ["current location", "current city", "where are you located"], "text", False),
    # Workday application-form fields (the device type is the only one with a seeded answer)
    ("First name", ["first name", "given name", "given names", "given name s"], "text", False),
    ("Last name", ["last name", "family name", "surname"], "text", False),
    ("Phone number", ["phone number", "mobile number"], "text", False),
    ("Phone device type", ["phone device type", "device type"], "choice", False),
    ("Country phone code", ["country phone code", "phone country code", "country code"], "text", False),
    ("Address line 1", ["address line 1", "address"], "text", False),
    ("City", ["city"], "text", False),
    ("State", ["state", "state province", "province"], "choice", False),
    ("Postal code", ["postal code", "pin code", "zip code", "postcode"], "text", False),
    ("Country", ["country", "country territory"], "choice", False),
    ("How did you hear about us", ["how did you hear about us", "source", "referral source"], "choice", False),
    # Workday My Experience (R16): Education degree / field of study, Social Network URLs LinkedIn
    ("Degree", ["degree", "highest degree"], "choice", False),
    ("Field of study", ["field of study", "major", "specialization", "specialisation"], "choice", False),
    ("LinkedIn URL", ["linkedin", "linkedin url", "linkedin profile", "linkedin profile url", "social network url"],
     "text", False),
    # Owner decision A (Workday round 3): "Have you worked for <company> before?" is answered "No".
    ("Previously worked for this company", ["previously worked for this company"], "choice", False),
)
SEED_ANSWERS = {"Phone device type": "Mobile", "Previously worked for this company": "No"}


# One-time fixes to seeded aliases that matched questions they do not answer: (label, the aliases as
# first seeded, the aliases now). Applied only while the entry is untouched (old aliases, blank answer).
SEED_ALIAS_FIXES = (
    ("Total experience (years)",
     ["total experience", "total years of experience", "years of experience"],
     ["total experience", "total years of experience"]),
    ("Authorised to work in India",
     ["authorized to work", "authorised to work", "work authorization"],
     ["authorized to work in india", "authorised to work in india", "work authorization in india",
      "work authorisation in india"]),
)


def _fix_seed_aliases(session: Session) -> None:
    for label, old, new in SEED_ALIAS_FIXES:
        for entry in session.scalars(select(AnswerEntry).where(AnswerEntry.label == label)):
            if list(entry.aliases or []) == old and not (entry.answer or "").strip():
                entry.aliases = list(new)


# Round 7: questions in repeating sections became "<Section> — <Label>". A bare "From" / "To" saved
# earlier was only ever asked by Work Experience (Haleon), so it keeps answering that section and never
# Education's "From".
LEGACY_SECTION_ALIASES = {"from": "Work Experience \u2014 From", "to": "Work Experience \u2014 To"}


def _legacy_section_aliases(session: Session) -> None:
    for entry in session.scalars(select(AnswerEntry)):
        alias = LEGACY_SECTION_ALIASES.get((entry.label or "").strip().lower())
        if alias and alias not in (entry.aliases or []):
            entry.aliases = [*(entry.aliases or []), alias]


# LinkedIn applies slowly: an account restriction is the risk, so a low cap and long gaps.
PORTAL_SETTINGS_SEED = {"linkedin": {"daily_apply_cap": 10, "gap_min_seconds": 300, "gap_max_seconds": 900,
                                     "linkcheck_daily_cap": 20},
                        "greenhouse": {"daily_apply_cap": 10, "gap_min_seconds": 180, "gap_max_seconds": 480},
                        # Owner's call 2026-12-15: 15 a day, 3-8 minutes apart.
                        "instahyre": {"daily_apply_cap": 15, "gap_min_seconds": 180, "gap_max_seconds": 480}}


def ensure_defaults(session: Session) -> None:
    for portal in PORTALS:
        if session.get(PortalSettings, portal) is None:
            session.add(PortalSettings(portal=portal, **PORTAL_SETTINGS_SEED.get(portal, {})))
        if session.get(PortalState, portal) is None:
            session.add(PortalState(portal=portal))
    for portal in SOURCE_PORTALS:  # (linkedin is in both lists; the first loop already added its state)
        if session.get(PortalState, portal) is None:
            session.add(PortalState(portal=portal))
    if session.get(AppSettings, 1) is None:
        session.add(AppSettings(id=1))
    if session.scalar(select(AnswerEntry.id).limit(1)) is None:
        for label, aliases, kind, sensitive in ANSWER_SEED:
            session.add(AnswerEntry(label=label, aliases=list(aliases), kind=kind, sensitive=sensitive,
                                    answer=SEED_ANSWERS.get(label, "")))
    session.flush()
    have = {(lbl or "").strip().lower() for lbl in session.scalars(select(AnswerEntry.label))}
    for label, aliases, kind, sensitive in ANSWER_SEED:  # top up installs that predate newer seeds
        if label.lower() not in have:
            session.add(AnswerEntry(label=label, aliases=list(aliases), kind=kind, sensitive=sensitive,
                                    answer=SEED_ANSWERS.get(label, "")))
    _fix_seed_aliases(session)
    _legacy_section_aliases(session)
    session.commit()


class MissedJob(Base):
    """A posting that matches the owner's skills but that a profile setting filtered out (Analytics → Filtered
    out). One row per posting, however often it is scanned."""
    __tablename__ = "missed_jobs"
    __table_args__ = (UniqueConstraint("portal", "portal_job_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    portal: Mapped[str]
    portal_job_id: Mapped[str]
    dedupe_key: Mapped[str] = mapped_column(index=True)
    title: Mapped[str] = mapped_column(default="")
    company: Mapped[str] = mapped_column(default="")
    url: Mapped[str] = mapped_column(default="")
    location_text: Mapped[str] = mapped_column(default="")
    salary_text: Mapped[str] = mapped_column(default="")
    work_mode: Mapped[str | None] = mapped_column(default=None)
    job_type: Mapped[str | None] = mapped_column(default=None)
    company_type: Mapped[str | None] = mapped_column(default=None)
    exp_min: Mapped[int | None] = mapped_column(default=None)
    exp_max: Mapped[int | None] = mapped_column(default=None)
    posted_at: Mapped[datetime | None] = _tstamp(default=None)
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    scores: Mapped[dict] = mapped_column(JSON, default=dict)  # profile id -> keyword score
    first_seen_at: Mapped[datetime] = _tstamp(default=now_utc)
    last_seen_at: Mapped[datetime] = _tstamp(default=now_utc)


class WantedAnswer(Base):
    """A question a company's form asked that the Answer bank could not answer (wanted.py)."""
    __tablename__ = "wanted_answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)  # the normalised question
    label: Mapped[str]
    kind: Mapped[str] = mapped_column(default="text")
    options: Mapped[list[str]] = mapped_column(JSON, default=list)
    companies: Mapped[list[str]] = mapped_column(JSON, default=list)
    dismissed: Mapped[bool] = mapped_column(default=False)
    last_at: Mapped[datetime] = _tstamp(default=now_utc)


class SiteCheck(Base):
    """The last look at a waiting job's page on the company's site (site_check.py)."""
    __tablename__ = "site_checks"

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    checked_at: Mapped[datetime] = _tstamp(default=now_utc)
    missing: Mapped[int] = mapped_column(default=0)  # 404s in a row
    closed_at: Mapped[datetime | None] = _tstamp(default=None)  # put back by the owner after this: left alone


class SeenPosting(Base):
    """A posting dropped as a cross-portal duplicate, so later scans skip it without a detail fetch."""
    __tablename__ = "seen_postings"
    __table_args__ = (UniqueConstraint("portal", "portal_job_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    portal: Mapped[str]
    portal_job_id: Mapped[str]
    reason: Mapped[str] = mapped_column(default="")
    seen_at: Mapped[datetime] = _tstamp(default=now_utc)


class WorkdayCompany(Base):
    __tablename__ = "workday_companies"
    __table_args__ = (UniqueConstraint("host", "site"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    careers_url: Mapped[str]  # canonical: https://<host>/<site>
    host: Mapped[str]
    tenant: Mapped[str]
    site: Mapped[str]
    source: Mapped[str] = mapped_column(default="owner")  # owner | naukri
    enabled: Mapped[bool] = mapped_column(default=True)
    last_scan_at: Mapped[datetime | None] = _tstamp(default=None)
    next_scan_at: Mapped[datetime | None] = _tstamp(default=None)
    fail_streak: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = _tstamp(default=now_utc)


class WorkdayAccount(Base):
    """Whether a company's Workday accepts the saved password (workday_accounts.py). Never the password."""
    __tablename__ = "workday_accounts"

    tenant: Mapped[str] = mapped_column(primary_key=True)
    state: Mapped[str]  # ok | saved | unconfirmed | refused
    updated_at: Mapped[datetime] = _tstamp(default=now_utc)


class HistoryEntry(Base):
    """One job or one school of the owner (history.py), in the order they entered them."""
    __tablename__ = "history_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]  # work | education
    position: Mapped[int] = mapped_column(default=0)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class TopicAnswer(Base):
    """The owner's confirmed answer to a common question in any wording (topics.py)."""
    __tablename__ = "topic_answers"

    topic: Mapped[str] = mapped_column(primary_key=True)
    answer: Mapped[str]  # Yes | No


class GreenhouseCompany(Base):
    """A Greenhouse job board (company token) whose public Job Board API is scanned."""
    __tablename__ = "greenhouse_companies"
    __table_args__ = (UniqueConstraint("token", "api_host"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    token: Mapped[str]
    api_host: Mapped[str] = mapped_column(default="boards-api.greenhouse.io")
    source: Mapped[str] = mapped_column(default="owner")  # owner | naukri | linkedin | careers | ...
    enabled: Mapped[bool] = mapped_column(default=True)
    last_scan_at: Mapped[datetime | None] = _tstamp(default=None)
    next_scan_at: Mapped[datetime | None] = _tstamp(default=None)
    fail_streak: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = _tstamp(default=now_utc)


class Company(Base):
    """What the app knows about an employer, keyed by companies.company_key: the rating a portal sent
    with its jobs, and the owner's own tags / hidden auto tags."""
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    rating: Mapped[float | None] = mapped_column(default=None)
    rating_count: Mapped[int | None] = mapped_column(default=None)
    rating_url: Mapped[str | None] = mapped_column(default=None)
    rating_at: Mapped[datetime | None] = _tstamp(default=None)
    user_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    removed_tags: Mapped[list[str]] = mapped_column(JSON, default=list)


class PushSubscription(Base):
    """A browser's Web Push subscription. The endpoint and keys are secrets: never logged or returned."""
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(unique=True)
    p256dh: Mapped[str]
    auth: Mapped[str]
    created_at: Mapped[datetime] = _tstamp(default=now_utc)
