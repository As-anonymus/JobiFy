from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    pass


def make_engine(url: str, **kwargs) -> Engine:
    if url.startswith("sqlite"):
        kwargs.setdefault("connect_args", {"check_same_thread": False})
    return create_engine(url, **kwargs)


def init_db(engine: Engine) -> None:
    from . import models  # noqa: F401  (register tables on Base.metadata)

    Base.metadata.create_all(engine)
    with Session(engine) as session:
        models.ensure_defaults(session)


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: a Session bound to the app's engine."""
    with Session(request.app.state.engine) as session:
        yield session
