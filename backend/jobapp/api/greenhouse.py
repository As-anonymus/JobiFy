import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from jobapp.api.schemas import GreenhouseCompanyIn, GreenhouseCompanyOut, GreenhouseCompanyPatch
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import GreenhouseCompany
from jobapp.portals.greenhouse.adapter import NOT_A_BOARD
from jobapp.portals.greenhouse.urls import api_base, parse_board

router = APIRouter(prefix="/api/greenhouse", tags=["greenhouse"], dependencies=[Depends(require_owner)])


async def fetch_board(token: str, api_host: str) -> dict | None:
    """The board's public record ({"name": ...}), or None when Greenhouse has no such board."""
    async with httpx.AsyncClient(timeout=20.0) as http:
        try:
            r = await http.get(api_base(token, api_host))
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="Greenhouse did not answer; try again")
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail=f"Greenhouse answered HTTP {r.status_code}; try again")
    try:
        body = r.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _get(session: Session, company_id: int) -> GreenhouseCompany:
    company = session.get(GreenhouseCompany, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@router.get("/companies", response_model=list[GreenhouseCompanyOut])
def list_companies(session: Session = Depends(get_session)):
    return session.scalars(select(GreenhouseCompany).order_by(GreenhouseCompany.id)).all()


@router.post("/companies", response_model=GreenhouseCompanyOut, status_code=201)
async def create_company(body: GreenhouseCompanyIn, session: Session = Depends(get_session)):
    found = parse_board(body.link)
    if found is None:
        raise HTTPException(status_code=422, detail="Paste a Greenhouse link or a board name")
    token, api_host = found
    if session.scalar(select(GreenhouseCompany.id).where(GreenhouseCompany.token == token,
                                                         GreenhouseCompany.api_host == api_host)):
        raise HTTPException(status_code=409, detail="Company already added")
    board = await fetch_board(token, api_host)
    if board is None:
        raise HTTPException(status_code=422, detail=NOT_A_BOARD)
    company = GreenhouseCompany(name=(str(board.get("name") or "").strip() or token), token=token,
                                api_host=api_host, source="owner")
    session.add(company)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Company already added")
    return company


@router.patch("/companies/{company_id}", response_model=GreenhouseCompanyOut)
def patch_company(company_id: int, body: GreenhouseCompanyPatch, session: Session = Depends(get_session)):
    company = _get(session, company_id)
    company.enabled = body.enabled
    if body.enabled:  # turning a board back on scans it at the next Greenhouse scan
        company.next_scan_at, company.fail_streak, company.last_error = None, 0, ""
    session.commit()
    return company


@router.delete("/companies/{company_id}", status_code=204)
def delete_company(company_id: int, session: Session = Depends(get_session)):
    session.delete(_get(session, company_id))
    session.commit()
    return Response(status_code=204)
