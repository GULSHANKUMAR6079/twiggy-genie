"""SQLAlchemy declarative base and portable JSON/JSONB type helper."""

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Uses native JSONB on PostgreSQL and standard JSON on SQLite (local tests)
JSONType = JSON().with_variant(JSONB(), "postgresql")
