from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.auth import require_owner
from jobapp.config import has_secret
from jobapp.db import get_session
from jobapp.models import WorkdayCompany

router = APIRouter(prefix="/api/connections", tags=["connections"], dependencies=[Depends(require_owner)])


@router.get("")
def connections(session: Session = Depends(get_session)) -> dict:
    tenants = sorted({t for t in session.scalars(select(WorkdayCompany.tenant))})
    return {
        "google": True,
        "gmail": {"connected": has_secret("gmail_refresh_token")},
        "workday_tenants": [{"tenant": t, "has_password": has_secret(f"workday_password:{t}")} for t in tenants],
    }
