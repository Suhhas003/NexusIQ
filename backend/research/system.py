"""A throwaway NexusIQ instance for experiments: a temporary SQLite database migrated with Alembic, the real FastAPI
app behind a TestClient, and a session factory for service-level calls. Nothing touches the development database."""

from __future__ import annotations

import secrets
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db.session import get_db, get_session_factory, make_engine
from app.main import app

BACKEND = Path(__file__).resolve().parents[1]


@dataclass
class System:
    client: TestClient
    factory: sessionmaker
    password: str

    def user(self, name: str = "Experiment user") -> dict:
        email = f"exp-{uuid.uuid4().hex[:10]}@example.com"
        r = self.client.post("/api/v1/auth/register", json={"email": email, "full_name": name,
                                                            "password": self.password})
        assert r.status_code == 201, r.text
        r = self.client.post("/api/v1/auth/login", json={"email": email, "password": self.password})
        assert r.status_code == 200, r.text
        return {"email": email, "headers": {"Authorization": f"Bearer {r.json()['access_token']}"}}

    def org(self, user: dict, name: str = "Experiment org (synthetic)") -> tuple[str, dict]:
        r = self.client.post("/api/v1/organizations", json={"name": name}, headers=user["headers"])
        assert r.status_code == 201, r.text
        oid = r.json()["id"]
        return oid, {**user["headers"], "X-Org-Id": oid}

    def job(self, h: dict, r) -> dict:
        assert r.status_code == 202, r.text
        return self.client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()


@contextmanager
def temp_system():
    tmp = Path(tempfile.mkdtemp(prefix="nexusiq_exp_"))
    url = f"sqlite:///{(tmp / 'exp.db').as_posix()}"
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    engine = make_engine(url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_session_factory] = lambda: factory
    try:
        with TestClient(app) as c:
            yield System(c, factory, "Exp-" + secrets.token_urlsafe(12) + "9a!")
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)
