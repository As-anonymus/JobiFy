from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.schemas import ProfileIn, ProfileOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import Profile

router = APIRouter(prefix="/api/profiles", tags=["profiles"], dependencies=[Depends(require_owner)])


def _get_active(session: Session, profile_id: int) -> Profile:
    profile = session.get(Profile, profile_id)
    if profile is None or profile.archived:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@router.get("", response_model=list[ProfileOut])
def list_profiles(session: Session = Depends(get_session)):
    return session.scalars(select(Profile).where(Profile.archived.is_(False)).order_by(Profile.id)).all()


@router.post("", response_model=ProfileOut, status_code=201)
def create_profile(body: ProfileIn, session: Session = Depends(get_session)):
    profile = Profile(**body.model_dump())
    session.add(profile)
    session.commit()
    return profile


@router.get("/{profile_id}", response_model=ProfileOut)
def get_profile(profile_id: int, session: Session = Depends(get_session)):
    return _get_active(session, profile_id)


@router.put("/{profile_id}", response_model=ProfileOut)
def update_profile(profile_id: int, body: ProfileIn, session: Session = Depends(get_session)):
    profile = _get_active(session, profile_id)
    for key, value in body.model_dump().items():
        setattr(profile, key, value)
    session.commit()
    return profile


@router.delete("/{profile_id}", status_code=204)
def archive_profile(profile_id: int, session: Session = Depends(get_session)):
    _get_active(session, profile_id).archived = True
    session.commit()
    return Response(status_code=204)
