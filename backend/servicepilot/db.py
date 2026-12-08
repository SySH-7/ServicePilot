"""Database access and shared UTC clock."""

import os
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql+pymysql://pilot:pilot@127.0.0.1:3407/servicepilot?charset=utf8mb4",
)


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Store naive UTC timestamps consistently across MySQL connections."""
    return datetime.now(UTC).replace(tzinfo=None)


def utc_iso(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value is not None else None


engine_options = {"pool_pre_ping": True}
if DATABASE_URL.startswith("mysql"):
    engine_options["isolation_level"] = "READ COMMITTED"
engine = create_engine(DATABASE_URL, **engine_options)

if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as session:
        yield session


Db = Annotated[Session, Depends(get_db)]
