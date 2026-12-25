"""Shared pytest fixtures using an isolated seeded test database per module."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import SessionLocal, reset_engine

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def seeded_db_url(tmp_path_factory: pytest.TempPathFactory) -> Generator[str, None, None]:
    db_path = tmp_path_factory.mktemp("twiggy_test_db") / "test.db"
    url = f"sqlite:///{db_path.as_posix()}"
    eng = reset_engine(url)
    Base.metadata.create_all(bind=eng)

    # Import official dataset into isolated test DB
    import sys

    scripts_dir = str(ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from import_dataset import import_dataset

    with SessionLocal() as db:
        stats = import_dataset(db, raw_dir=ROOT / "data" / "raw")
        assert stats["restaurants_inserted"] == 120
        assert stats["dishes_inserted"] == 3000

    yield url
    eng.dispose()


@pytest.fixture(scope="module")
def client(seeded_db_url: str) -> Generator[TestClient, None, None]:
    get_settings.cache_clear()
    from app.main import create_app

    app = create_app()
    with TestClient(app) as tc:
        yield tc
