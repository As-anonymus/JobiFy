from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.apify import ACTORS, DEFAULT_CAP_USD, _month
from jobapp.auth import require_owner
from jobapp.config import delete_secret, has_secret, set_secret
from jobapp.db import get_session
from jobapp.models import SOURCE_PORTALS, ApifyUsage, AppSettings, PortalState, WorkdayCompany
from jobapp.portals.base import SOURCE_LABELS
from jobapp.timeutil import now_utc

router = APIRouter(prefix="/api/connections", tags=["connections"], dependencies=[Depends(require_owner)])

MAX_TOKEN_LENGTH = 200
MAX_CAP_USD = 5.0


class TokenIn(BaseModel):
    # Length is checked in the handler: a validation error would echo the token back in its body.
    token: str


class CapIn(BaseModel):
    cap_usd: float = Field(ge=0, le=MAX_CAP_USD)


def _apify(session: Session) -> dict:
    month = _month(now_utc())
    used = dict(session.execute(select(ApifyUsage.source, func.sum(ApifyUsage.usd))
                                .where(ApifyUsage.month == month).group_by(ApifyUsage.source)).all())
    settings = session.get(AppSettings, 1)
    sources = []
    for portal in SOURCE_PORTALS:
        state = session.get(PortalState, portal)
        sources.append({
            "portal": portal,
            "label": SOURCE_LABELS[portal],
            "used_usd": round(used.get(portal) or 0.0, 6),
            "sub_budget_usd": ACTORS[portal].sub_budget_usd,
            "health": state.health if state else "ok",
            "last_error": state.last_error if state else "",
            "last_scan_at": state.last_scan_at if state else None,
            "next_scan_at": state.next_scan_at if state else None,
        })
    return {
        "connected": has_secret("apify_token"),
        "cap_usd": settings.apify_cap_usd if settings else DEFAULT_CAP_USD,
        "used_usd": round(sum(s["used_usd"] for s in sources), 6),
        "sources": sources,
    }


@router.get("")
def connections(session: Session = Depends(get_session)) -> dict:
    tenants = sorted({t for t in session.scalars(select(WorkdayCompany.tenant))})
    return {
        "google": True,
        "gmail": {"connected": has_secret("gmail_refresh_token")},
        "workday_tenants": [{"tenant": t, "has_password": has_secret(f"workday_password:{t}")} for t in tenants],
        "apify": _apify(session),
    }


@router.put("/apify", status_code=204)
def put_apify_token(body: TokenIn, session: Session = Depends(get_session)) -> Response:
    token = body.token.strip()
    if not token or len(token) > MAX_TOKEN_LENGTH:
        raise HTTPException(status_code=422, detail=f"Token must be 1-{MAX_TOKEN_LENGTH} characters")
    try:
        set_secret("apify_token", token)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    for state in session.scalars(select(PortalState).where(PortalState.portal.in_(SOURCE_PORTALS),
                                                           PortalState.health == "needs_token")):
        state.health, state.last_error = "ok", ""
    session.commit()
    return Response(status_code=204)


@router.delete("/apify", status_code=204)
def delete_apify_token() -> Response:
    try:
        delete_secret("apify_token")
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Keychain unavailable") from None
    return Response(status_code=204)


@router.put("/apify/cap", status_code=204)
def put_apify_cap(body: CapIn, session: Session = Depends(get_session)) -> Response:
    settings = session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        session.add(settings)
    settings.apify_cap_usd = body.cap_usd
    session.commit()
    return Response(status_code=204)
