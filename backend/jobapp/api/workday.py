from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from jobapp import workday_accounts
from jobapp.api.schemas import WorkdayCompanyIn, WorkdayCompanyOut, WorkdayCompanyPatch, WorkdayPasswordIn
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import WorkdayCompany
from jobapp.portals.workday.accounts import has_password, set_password
from jobapp.portals.workday.urls import parse_careers_url

MAX_PASSWORD_LENGTH = 200

router = APIRouter(prefix="/api/workday", tags=["workday"], dependencies=[Depends(require_owner)])


def _get(session: Session, company_id: int) -> WorkdayCompany:
    company = session.get(WorkdayCompany, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@router.get("/companies", response_model=list[WorkdayCompanyOut])
def list_companies(session: Session = Depends(get_session)):
    waiting = workday_accounts.all_waiting(session)
    out = []
    for c in session.scalars(select(WorkdayCompany).order_by(WorkdayCompany.id)):
        state = workday_accounts.state(session, c.tenant) or ("set" if has_password(c.tenant) else "none")
        out.append(WorkdayCompanyOut.model_validate(c).model_copy(update={
            "account": state, "waiting": len(waiting.get(c.host.lower(), [])), "sign_in_url": f"{c.careers_url}/login"}))
    return out


def _by_tenant(session: Session, tenant: str) -> WorkdayCompany:
    company = session.scalar(select(WorkdayCompany).where(WorkdayCompany.tenant == tenant).limit(1))
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@router.put("/accounts/{tenant}/password", status_code=204)
def save_password(tenant: str, body: WorkdayPasswordIn, session: Session = Depends(get_session)) -> Response:
    """The owner's own password for a company's Workday: straight to the Keychain, never returned or logged."""
    _by_tenant(session, tenant)
    if not body.password or len(body.password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(status_code=422, detail=f"Password must be 1-{MAX_PASSWORD_LENGTH} characters")
    try:
        set_password(tenant, body.password)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    workday_accounts.note(session, tenant, workday_accounts.SAVED)
    session.commit()
    return Response(status_code=204)


@router.post("/accounts/{tenant}/review")
def back_to_review(tenant: str, session: Session = Depends(get_session)) -> dict:
    return {"count": workday_accounts.back_to_review(session, _by_tenant(session, tenant).host)}


@router.post("/companies", response_model=WorkdayCompanyOut, status_code=201)
def create_company(body: WorkdayCompanyIn, session: Session = Depends(get_session)):
    try:
        site = parse_careers_url(body.careers_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if session.scalar(select(WorkdayCompany.id).where(func.lower(WorkdayCompany.host) == site.host.lower(),
                                                      func.lower(WorkdayCompany.site) == site.site.lower())):
        raise HTTPException(status_code=409, detail="Company already added")
    company = WorkdayCompany(name=body.name, careers_url=f"{site.base_url}/{site.site}", host=site.host,
                             tenant=site.tenant, site=site.site, source="owner")
    session.add(company)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Company already added")
    return company


@router.patch("/companies/{company_id}", response_model=WorkdayCompanyOut)
def patch_company(company_id: int, body: WorkdayCompanyPatch, session: Session = Depends(get_session)):
    company = _get(session, company_id)
    company.enabled = body.enabled
    session.commit()
    return company


@router.delete("/companies/{company_id}", status_code=204)
def delete_company(company_id: int, session: Session = Depends(get_session)):
    session.delete(_get(session, company_id))
    session.commit()
    return Response(status_code=204)
