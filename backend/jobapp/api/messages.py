"""Recruiter messages from a job site's inbox (Instahyre's): new ones on Home until the owner taps Done."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.api.schemas import PortalMessageOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import PortalMessage

router = APIRouter(prefix="/api/messages", tags=["messages"], dependencies=[Depends(require_owner)])


@router.get("", response_model=list[PortalMessageOut])
def new_messages(session: Session = Depends(get_session)):
    return session.scalars(select(PortalMessage).where(PortalMessage.state == "new")
                           .order_by(PortalMessage.sent_at.desc(), PortalMessage.id.desc())).all()


@router.post("/{message_id}/done", status_code=204)
def done(message_id: int, session: Session = Depends(get_session)) -> Response:
    m = session.get(PortalMessage, message_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Message not found")
    m.state = "done"
    session.commit()
    return Response(status_code=204)
