from collections.abc import Iterator
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import DateTime, Engine, TypeDecorator, create_engine
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes; SQLite drops tzinfo, so restore it on load."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime not allowed; use a timezone-aware value")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)


def make_engine(url: str, **kwargs) -> Engine:
    if url.startswith("sqlite"):
        kwargs.setdefault("connect_args", {"check_same_thread": False})
    return create_engine(url, **kwargs)


def init_db(engine: Engine) -> None:
    from . import models  # noqa: F401  (register tables on Base.metadata)

    from .migrate import ensure_columns

    Base.metadata.create_all(engine)
    ensure_columns(engine)
    with Session(engine) as session:
        models.ensure_defaults(session)


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: a Session bound to the app's engine."""
    with Session(request.app.state.engine) as session:
        yield session
