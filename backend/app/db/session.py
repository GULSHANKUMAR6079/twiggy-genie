"""Database engine and session factory supporting PostgreSQL (Neon/local) and SQLite."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_DEFAULT_SQLITE_PATH = (Path(__file__).resolve().parents[3] / "twiggy_dev.db").as_posix()


def normalize_database_url(url: str) -> str:
    """Normalize postgres URLs to psycopg v3 dialect; fallback to local SQLite if placeholder."""
    cleaned = (url or "").strip()
    if not cleaned or "USER:PASSWORD@HOST" in cleaned:
        return f"sqlite:///{_DEFAULT_SQLITE_PATH}"
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def build_engine(database_url: str | None = None) -> Engine:
    raw_url = database_url if database_url is not None else get_settings().database_url
    url = normalize_database_url(raw_url)
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        # Recycle pooled PostgreSQL connections before Neon's 5-minute scale-to-zero idle close
        kwargs["pool_recycle"] = 240
    engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _conn_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def reset_engine(database_url: str) -> Engine:
    """Rebind module engine/sessionmaker in place (used by tests and CLI tools)."""
    global engine
    engine.dispose()
    engine = build_engine(database_url)
    SessionLocal.configure(bind=engine)
    return engine


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
