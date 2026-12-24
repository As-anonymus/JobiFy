from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from jobapp.models import PORTALS

WorkMode = Literal["remote", "hybrid", "office"]
JobType = Literal["full_time", "contract"]


def _clean(items: list[str]) -> list[str]:
    """Trim, drop blanks, de-duplicate case-insensitively (first spelling and order kept)."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        item = item.strip()
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


class ProfileIn(BaseModel):
    name: str
    keywords: list[str]
    block_words: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    work_modes: list[WorkMode] = Field(default_factory=list)
    job_types: list[JobType] = Field(default_factory=list)
    company_types: list[str] = Field(default_factory=list)
    skip_companies: list[str] = Field(default_factory=list)
    exp_min: int | None = None
    exp_max: int | None = None
    posted_within_days: Annotated[int, Field(ge=1, le=30)] = 3
    min_score: Annotated[int, Field(ge=0, le=100)] = 40
    min_ctc_lpa: Annotated[int, Field(ge=0)] | None = None
    auto_apply: bool = False
    portal_auto_apply: dict[str, StrictBool | None] = Field(default_factory=lambda: {"workday": False, "greenhouse": False, "instahyre": False})
    email_template: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v

    @field_validator("keywords", "block_words", "locations", "work_modes", "job_types",
                     "company_types", "skip_companies")
    @classmethod
    def _lists(cls, v: list[str]) -> list[str]:
        return _clean(v)

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("at least one keyword is required")
        return v

    @field_validator("portal_auto_apply")
    @classmethod
    def _portals(cls, v: dict[str, StrictBool | None]) -> dict[str, StrictBool | None]:
        unknown = set(v) - set(PORTALS)
        if unknown:
            raise ValueError(f"unknown portals: {sorted(unknown)}")
        return v

    @model_validator(mode="after")
    def _exp_range(self):
        if self.exp_min is not None and self.exp_max is not None and self.exp_min > self.exp_max:
            raise ValueError("exp_min must be <= exp_max")
        return self


class ProfileOut(ProfileIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    # On save: Review jobs queued because auto-apply was just switched on for their site.
    queued_from_review: int = 0


def _parse_hhmm(name: str, value: str) -> tuple[int, int]:
    try:
        hours, minutes = value.split(":")
        if len(hours) != 2 or len(minutes) != 2:
            raise ValueError
        h, m = int(hours), int(minutes)
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError
    except ValueError:
        raise ValueError(f"{name} must be a time in HH:MM format") from None
    return h, m


class PortalSettingsIn(BaseModel):
    scan_min_minutes: Annotated[int, Field(ge=1)]
    scan_max_minutes: Annotated[int, Field(ge=1)]
    gap_min_seconds: Annotated[int, Field(ge=1)]
    gap_max_seconds: Annotated[int, Field(ge=1)]
    daily_apply_cap: Annotated[int, Field(ge=1, le=200)]
    active_start: str
    active_end: str

    @model_validator(mode="after")
    def _rules(self):
        if self.scan_min_minutes > self.scan_max_minutes:
            raise ValueError("scan_min_minutes must be ≤ scan_max_minutes")
        if self.gap_min_seconds > self.gap_max_seconds:
            raise ValueError("gap_min_seconds must be ≤ gap_max_seconds")
        start = _parse_hhmm("active_start", self.active_start)
        end = _parse_hhmm("active_end", self.active_end)
        if start >= end:
            raise ValueError("active_start must be before active_end")
        return self


class PortalSettingsOut(PortalSettingsIn):
    model_config = ConfigDict(from_attributes=True)

    portal: str


class AppSettingsIn(BaseModel):
    daily_mail_cap: Annotated[int, Field(ge=1, le=100)]
    tailor_enabled: StrictBool
    owner_name: Annotated[str, Field(max_length=80)] | None = None  # None leaves it unchanged
    # Recruiter mail: None leaves each unchanged; a blank follow-up template restores the default.
    mail_enabled: StrictBool | None = None
    followup_days: Annotated[int, Field(ge=1, le=14)] | None = None
    followup_template: Annotated[str, Field(max_length=4000)] | None = None


class AppSettingsOut(AppSettingsIn):
    model_config = ConfigDict(from_attributes=True)

    paused: bool
    owner_name: str = ""
    mail_enabled: bool = False
    followup_days: int = 4
    followup_template: str = ""  # the effective template (the default when none is saved)
    gmail_can_send: bool = False

    @field_validator("followup_template", mode="before")
    @classmethod
    def _default_template(cls, value):
        from jobapp.mailer import DEFAULT_FOLLOWUP

        return value if value else DEFAULT_FOLLOWUP


class MailOut(BaseModel):
    id: int
    application_id: int
    company: str
    role: str
    to_addr: str
    state: str
    sent_at: datetime | None = None
    followup_due_at: datetime | None = None
    followup_sent_at: datetime | None = None
    followup_state: str = "none"
    replied_at: datetime | None = None
    reply_snippet: str | None = None
    error: str = ""
    gmail_url: str | None = None


class JobCard(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    portal: str
    title: str
    company: str
    url: str
    location_text: str
    work_mode: str | None
    job_type: str | None
    salary_text: str
    posted_at: datetime | None
    emails: list[str]
    external_url: str | None
    external_kind: str | None
    skills: list[str] = Field(default_factory=list)

    @field_validator("skills", mode="before")
    @classmethod
    def _skills_default(cls, v):
        return v or []


class PendingQuestionOut(BaseModel):
    text: str
    kind: str = "text"
    options: list[str] = Field(default_factory=list)


class InviteOut(BaseModel):
    kind: str
    source: str | None
    form_url: str | None
    message: str
    reply_to: str | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    source: str
    detail: str
    at: datetime


class CompanyBrief(BaseModel):
    key: str
    rating: float | None = None
    rating_count: int | None = None
    tags: list[str] = Field(default_factory=list)


class CompanyTagsIn(BaseModel):
    user_tags: list[str] = Field(default_factory=list, max_length=8)
    removed_tags: list[str] = Field(default_factory=list, max_length=40)


class CompanyOut(CompanyBrief):
    name: str
    rating_url: str | None = None
    auto_tags: list[str] = Field(default_factory=list)
    user_tags: list[str] = Field(default_factory=list)
    removed_tags: list[str] = Field(default_factory=list)
    applications: list["ApplicationCard"] = Field(default_factory=list)


class QueueLine(BaseModel):
    """Where a queued or applying job stands in its site's apply queue (Tracker only)."""
    state: Literal["applying", "next", "hold", "retry"]
    site: str = ""  # "Naukri": the site whose queue applies it
    note: str = ""  # hold: why the site is waiting and what to do; retry: the last error
    at: datetime | None = None  # next: when the next apply starts (when later than now); retry: when it tries again
    position: int | None = None  # next: 1 = the next job the site applies


class ApplicationCard(BaseModel):
    id: int
    status: str
    score: int
    matched_keywords: list[str]
    profile_name: str | None
    chips: list[str]
    updated_at: datetime
    job: JobCard
    pending_questions: list[PendingQuestionOut] = Field(default_factory=list)
    last_error: str = ""
    has_screenshot: bool = False
    portal_label: str = ""
    invite: InviteOut | None = None
    duplicate_of: dict | None = None  # {"title", "site", "status"}: the same job already acted on from another site
    found_via: str = "search"
    found_label: str = "Search"
    applied_at: datetime | None = None  # the first "applied" event: when the job was applied to
    last_event: EventOut | None = None  # the newest event: the card's "last activity" line
    interview_at: datetime | None = None
    interview_note: str | None = None
    mail: MailOut | None = None
    effort: str = "app"  # app | form | account | hand (effort.py)
    linkedin_unchecked: bool = False  # a LinkedIn job not yet checked: it may turn out to apply on a company site
    can_takeover: bool = False  # Take over is offered: needs_answer / failed on a portal with an adapter
    company: CompanyBrief | None = None  # rating and tags of the employer (companies.company_summary)
    fit: int | None = None  # percent of the job's skills the resume names (Review only; jobapp.fit)
    missing_skills: list[str] = Field(default_factory=list)
    queue: QueueLine | None = None  # queued / applying jobs on the Tracker: applying, next in line, on hold or retrying
    saved_at: datetime | None = None  # saved to apply to later on the company site (Review › Saved)


class MessageLink(BaseModel):
    text: str
    url: str


class PortalMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    portal: str
    application_id: int | None
    company: str
    job_title: str
    sender: str
    subject: str
    text: str
    links: list[MessageLink] = Field(default_factory=list)
    url: str
    state: str
    sent_at: datetime | None


class ApplicationDetail(ApplicationCard):
    events: list[EventOut]
    messages: list[PortalMessageOut] = Field(default_factory=list)  # recruiter messages from the site's inbox
    description: str = ""  # the job's full description; detail only, to keep list cards small


class QuestionAnswerIn(BaseModel):
    question: str
    answer: str | list[str]
    same_as: int | None = None  # the owner tapped "Same as <entry>? Use it": the question joins that entry
    always: bool = False  # a common question (topics.py): the owner wants this answer for every wording of it


class AnswersIn(BaseModel):
    answers: list[QuestionAnswerIn]


class ReviewOut(BaseModel):
    ready: list[ApplicationCard]
    needs_answer: list[ApplicationCard]
    skipped: list[ApplicationCard] = Field(default_factory=list)
    saved: list[ApplicationCard] = Field(default_factory=list)  # saved for later, not applied yet, newest first


class SavedIn(BaseModel):
    saved: bool


class StatusIn(BaseModel):
    status: Literal["interview", "rejected", "offer", "applied"]


class TrackerCounts(BaseModel):
    all: int
    replied: int
    interview: int
    failed: int


class TrackerOut(BaseModel):
    items: list[ApplicationCard]
    counts: TrackerCounts


class TodayOut(BaseModel):
    applied: int
    mails_sent: int
    needs_review: int
    replies: int
    new_matches: int = 0
    scanned: int | None = None  # from ScanLog: null before the first row
    matched: int | None = None


class MetricsPrevOut(BaseModel):
    matches_7d: int = 0
    replies_7d: int = 0
    applied_7d: int = 0
    interviews_7d: int = 0


class MetricsOut(BaseModel):
    total_applied: int = 0
    matches_7d: int = 0
    replies_7d: int = 0
    interviews: int = 0
    applied_7d: int = 0
    interviews_7d: int = 0
    prev: MetricsPrevOut = Field(default_factory=MetricsPrevOut)


class SeriesOut(BaseModel):
    applied: list[int] = Field(default_factory=list)
    matches: list[int] = Field(default_factory=list)
    replies: list[int] = Field(default_factory=list)
    interviews: list[int] = Field(default_factory=list)


class PipelineOut(BaseModel):
    applied: int = 0
    interview: int = 0
    offer: int = 0
    rejected: int = 0


class ResumeOut(BaseModel):
    name: str
    size_bytes: int
    modified_at: datetime


class PortalHealthOut(BaseModel):
    portal: str
    health: str
    last_error: str
    next_scan_at: datetime | None
    last_scan_at: datetime | None
    applied_today: int
    applied_by_owner: int = 0  # marked as applied by the owner today; not in applied_today or the cap
    daily_apply_cap: int
    scanning: bool
    applying: bool
    queued: int
    queue_wait: str | None
    last_new: int
    paused: bool = False
    next_apply_at: datetime | None = None
    ready_to_queue: int = 0
    funnel: "FunnelOut | None" = None
    stuck: str | None = None


class FunnelOut(BaseModel):
    seen: int = 0
    duplicate: int = 0
    filtered: int = 0
    new: int = 0
    filtered_by: dict[str, int] = {}


class WorkerOut(BaseModel):
    paused: bool
    portals: list[PortalHealthOut]


class UpcomingOut(BaseModel):
    app_id: int
    company: str
    title: str
    interview_at: datetime
    note: str | None = None


class SkipAllIn(BaseModel):
    status: Literal["failed", "needs_answer"]


class InterviewIn(BaseModel):
    interview_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)


class OpenTakeover(BaseModel):
    id: int
    title: str
    company: str


class HomeOut(BaseModel):
    takeover: OpenTakeover | None = None
    today: TodayOut
    worker: WorkerOut
    needs_you: list[ApplicationCard]
    needs_counts: dict[str, int] = Field(default_factory=dict)  # all failed / needs_answer, not just shown
    pipeline: PipelineOut = Field(default_factory=PipelineOut)
    replies_7d: int = 0
    metrics: MetricsOut = Field(default_factory=MetricsOut)
    series: SeriesOut = Field(default_factory=SeriesOut)
    last_synced_at: datetime | None = None
    owner_name: str = ""
    upcoming: list[UpcomingOut] = Field(default_factory=list)


AnswerKind = Literal["text", "number", "yes_no", "choice", "date", "month", "year"]


class AnswerIn(BaseModel):
    label: str
    answer: str = ""
    aliases: list[str] = Field(default_factory=list)
    kind: AnswerKind = "text"
    sensitive: bool = False

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("label required")
        return v

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v: list[str]) -> list[str]:
        return _clean(v)


class AnswerOut(AnswerIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    usage_count: int
    updated_at: datetime


class WorkdayCompanyIn(BaseModel):
    name: str
    careers_url: str

    @field_validator("name", "careers_url")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("required")
        return v


class WorkdayPasswordIn(BaseModel):
    password: str  # length checked in the handler: a validation error would echo it back


class WorkdayCompanyPatch(BaseModel):
    enabled: bool


class WorkdayCompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    careers_url: str
    host: str
    tenant: str
    site: str
    source: str
    enabled: bool
    last_scan_at: datetime | None
    next_scan_at: datetime | None
    fail_streak: int
    last_error: str
    created_at: datetime
    # none | set | ok | saved | unconfirmed | refused; never the password
    account: str = "none"
    waiting: int = 0  # jobs that stopped at this company's sign-in
    sign_in_url: str = ""


CompanyOut.model_rebuild()
PortalHealthOut.model_rebuild()


class GreenhouseCompanyIn(BaseModel):
    link: str  # a board token or any Greenhouse board / job link

    @field_validator("link")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("required")
        return v


class GreenhouseCompanyPatch(BaseModel):
    enabled: bool


class GreenhouseCompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    token: str
    api_host: str
    source: str
    enabled: bool
    last_scan_at: datetime | None
    next_scan_at: datetime | None
    fail_streak: int
    last_error: str
    created_at: datetime


class _HistoryItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


_YearMonth = Annotated[str, Field(pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")]
_Year = Annotated[str, Field(pattern=r"^(\d{4})?$")]


class WorkItem(_HistoryItem):
    title: str = Field(min_length=1, max_length=200)
    company: str = Field(min_length=1, max_length=200)
    location: str = Field(default="", max_length=200)
    start: _YearMonth = ""
    end: _YearMonth = ""
    current: bool = False
    description: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def _dates(self):
        if self.current:
            self.end = ""
        if self.start and self.end and self.end < self.start:
            raise ValueError("The end is before the start")
        return self


class EducationItem(_HistoryItem):
    school: str = Field(min_length=1, max_length=200)
    degree: str = Field(default="", max_length=200)
    field: str = Field(default="", max_length=200)
    start: _Year = ""
    end: _Year = ""
    grade: str = Field(default="", max_length=50)

    @model_validator(mode="after")
    def _dates(self):
        if self.start and self.end and self.end < self.start:
            raise ValueError("The end is before the start")
        return self


class HistoryBody(BaseModel):
    work: list[WorkItem] = Field(default_factory=list, max_length=20)
    education: list[EducationItem] = Field(default_factory=list, max_length=20)
