"""Whether each Workday company accepts the saved password. The password itself is only in the Keychain
(portals/workday/accounts.py); this keeps a refused one from being tried again for every job."""
import re
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from jobapp.models import Application, ApplicationEvent, Job, WorkdayAccount
from jobapp.timeutil import now_utc

OK = "ok"                    # signed in with it
SAVED = "saved"              # typed in by the owner, not tried yet
UNCONFIRMED = "unconfirmed"  # made by a sign-up that did not finish: may be tried once
REFUSED = "refused"          # Workday said no: not tried again until a new one is saved
SAVE_HINT = "save a new password under Profile \u203a Workday companies"

_REFUSED = re.compile(r"^(?:Workday sign-in failed|An account for the owner's email already exists)")
_UNFINISHED = re.compile(r"^Workday account creation (?:failed|did not finish)")


def state(session: Session, tenant: str) -> str | None:
    row = session.get(WorkdayAccount, tenant)
    return row.state if row is not None else None


def note(session: Session, tenant: str, value: str) -> None:
    """Remember it (the caller commits)."""
    row = session.get(WorkdayAccount, tenant)
    if row is None:
        session.add(WorkdayAccount(tenant=tenant, state=value))
        session.flush()
    else:
        row.state, row.updated_at = value, now_utc()


def _host(job: Job) -> str:
    url = job.url if job.portal == "workday" else job.external_url
    host = (urlsplit(url or "").hostname or "").lower()
    return host if host.endswith(".myworkdayjobs.com") else ""


def _failed_at_sign_in(app: Application) -> bool:
    return bool(_REFUSED.search(app.last_error or "") or _UNFINISHED.search(app.last_error or ""))


def all_waiting(session: Session) -> dict[str, list[Application]]:
    """By site: jobs that never got past the sign-in, so nothing was sent for them."""
    rows = session.scalars(select(Application).options(joinedload(Application.job)).where(
        Application.status.in_(("skipped", "needs_answer", "failed")),
        Application.last_error.like("Workday%") | Application.last_error.like("An account for%")))
    out: dict[str, list[Application]] = {}
    for a in rows:
        if _failed_at_sign_in(a) and (host := _host(a.job)):
            out.setdefault(host, []).append(a)
    return out


def waiting(session: Session, host: str) -> list[Application]:
    return all_waiting(session).get(host.lower(), [])


def back_to_review(session: Session, host: str) -> int:
    """The owner's button: those jobs wait in Review again. Nothing is queued or sent."""
    now, apps = now_utc(), waiting(session, host)
    for a in apps:
        a.status, a.last_error, a.updated_at, a.pending_questions = "matched", "", now, []
        session.add(ApplicationEvent(application_id=a.id, kind="unskipped", source="owner", detail="", at=now))
    session.commit()
    return len(apps)


def seed(session: Session) -> None:
    """Once, on the first start with this table: read the companies' newest outcome from older applications."""
    if session.scalar(select(WorkdayAccount.tenant).limit(1)) is not None:
        return
    seen: set[str] = set()
    for a in session.scalars(select(Application).options(joinedload(Application.job))
                             .order_by(Application.updated_at.desc(), Application.id.desc())):
        tenant = _host(a.job).split(".")[0]
        if not tenant or tenant in seen:
            continue
        if a.status in ("applied", "interview", "offer", "rejected"):
            seen.add(tenant)
        elif _failed_at_sign_in(a):
            seen.add(tenant)
            note(session, tenant, REFUSED if _REFUSED.search(a.last_error) else UNCONFIRMED)
    session.commit()
