"""Test fixtures.

The schema is created by running the real Alembic migrations (not metadata.create_all), so the
migrations themselves are under test. Set TEST_DATABASE_URL to run against PostgreSQL (CI does);
otherwise a temporary SQLite file is used.
"""

import os
import tempfile
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db, get_session_factory, make_engine
from app.main import app

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _test_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL") or get_settings().test_database_url
    if url:
        if url == get_settings().database_url:
            raise RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL: tests delete all rows")
        return url
    path = Path(tempfile.mkdtemp(prefix="nexusiq_test_")) / "test.db"
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture(scope="session")
def db_url() -> str:
    return _test_url()


@pytest.fixture(scope="session")
def alembic_cfg(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def engine(db_url: str, alembic_cfg: Config):
    eng = make_engine(db_url)
    command.downgrade(alembic_cfg, "base") if not db_url.startswith("sqlite") else None
    command.upgrade(alembic_cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture()
def db_session_factory(engine):
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    # Clean all rows between tests (children first).
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture()
def client(db_session_factory):
    def _get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_session_factory] = lambda: db_session_factory
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# ---------- helpers ----------

PASSWORD = "Str0ng-passw0rd!"


def register_and_login(client: TestClient, email: str | None = None, name: str = "Test User") -> dict:
    email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/v1/auth/register", json={"email": email, "full_name": name, "password": PASSWORD})
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"email": email, "token": token, "headers": {"Authorization": f"Bearer {token}"}}


def create_org(client: TestClient, user: dict, name: str = "ABC Retail (synthetic demo)") -> str:
    r = client.post("/api/v1/organizations", json={"name": name}, headers=user["headers"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def org_headers(user: dict, org_id: str) -> dict:
    return {**user["headers"], "X-Org-Id": org_id}
