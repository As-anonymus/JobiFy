"""Web Push endpoints. Subscription endpoints and keys are never logged or returned."""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from jobapp import push
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.models import PushSubscription

router = APIRouter(prefix="/api/push", tags=["push"], dependencies=[Depends(require_owner)])


class KeysIn(BaseModel):
    p256dh: str
    auth: str


class SubscribeIn(BaseModel):
    endpoint: str
    keys: KeysIn


class EndpointIn(BaseModel):
    endpoint: str


@router.get("/key")
def get_key() -> dict:
    return {"key": push.public_key()}


@router.post("/subscribe", status_code=204)
def subscribe(body: SubscribeIn, session: Session = Depends(get_session)) -> Response:
    if not body.endpoint.startswith("https://"):
        raise HTTPException(status_code=422, detail="Invalid push endpoint")
    sub = session.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub is None:
        session.add(PushSubscription(endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth))
    else:
        sub.p256dh, sub.auth = body.keys.p256dh, body.keys.auth
    session.commit()
    return Response(status_code=204)


@router.delete("/subscribe", status_code=204)
def unsubscribe(body: EndpointIn, session: Session = Depends(get_session)) -> Response:
    session.execute(delete(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    session.commit()
    return Response(status_code=204)


@router.post("/test")
def test() -> dict:
    return {"sent": push.send_test()}


@router.get("/status")
def status(endpoint: str = "", session: Session = Depends(get_session)) -> dict:
    found = bool(endpoint) and session.scalar(
        select(PushSubscription.id).where(PushSubscription.endpoint == endpoint)) is not None
    return {"subscribed": found}
