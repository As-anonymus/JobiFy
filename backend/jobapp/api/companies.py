from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.applications import card, with_relations
from jobapp.api.schemas import CompanyOut, CompanyTagsIn
from jobapp.auth import require_owner
from jobapp.companies import MAX_OWN_TAGS, auto_tags, clean_tags, company_key, list_name, tags_for
from jobapp.db import get_session
from jobapp.models import Application, Company, Job

router = APIRouter(prefix="/api/companies", tags=["companies"], dependencies=[Depends(require_owner)])


def _apps(session: Session, key: str) -> list[Application]:
    ids = [i for i, name in session.execute(select(Job.id, Job.company)) if company_key(name) == key]
    if not ids:
        return []
    apps = session.scalars(select(Application).where(Application.job_id.in_(ids)).options(*with_relations()))
    return sorted(apps, key=lambda a: a.updated_at, reverse=True)


def _out(session: Session, key: str, apps: list[Application]) -> CompanyOut:
    row = session.scalar(select(Company).where(Company.key == key))
    name = (row.name if row else None) or list_name(key) or (apps[0].job.company if apps else key)
    return CompanyOut(
        key=key, name=name,
        rating=row.rating if row else None, rating_count=row.rating_count if row else None,
        rating_url=row.rating_url if row else None,
        tags=tags_for(key, row), auto_tags=auto_tags(key),
        user_tags=(row.user_tags or []) if row else [], removed_tags=(row.removed_tags or []) if row else [],
        applications=[card(a) for a in apps],
    )


@router.get("/{key}", response_model=CompanyOut)
def get_company(key: str, session: Session = Depends(get_session)):
    apps = _apps(session, key)
    if not apps and list_name(key) is None and session.scalar(select(Company.id).where(Company.key == key)) is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return _out(session, key, apps)


@router.put("/{key}/tags", response_model=CompanyOut)
def set_tags(key: str, body: CompanyTagsIn, session: Session = Depends(get_session)):
    apps = _apps(session, key)
    row = session.scalar(select(Company).where(Company.key == key))
    if row is None:
        if not apps and list_name(key) is None:
            raise HTTPException(status_code=404, detail="Company not found")
        row = Company(key=key, name=list_name(key) or apps[0].job.company)
        session.add(row)
    try:
        user, removed = clean_tags(body.user_tags), clean_tags(body.removed_tags)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if len(user) > MAX_OWN_TAGS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_OWN_TAGS} tags")
    row.user_tags = user
    # Only auto tags can be hidden; a removed own tag is simply left out of user_tags.
    row.removed_tags = [t for t in removed if t.lower() in {a.lower() for a in auto_tags(key)}]
    session.commit()
    session.info.pop("_company_rows", None)
    return _out(session, key, apps)
