"""Test setup: fresh SQLite DB per session, authenticated TestClient."""
import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

# Fresh temp DB for the whole test session.
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["INTEGRATIONHUB_SECRET_KEY"] = "test-secret-key"
os.environ["INTEGRATIONHUB_AUTO_SEED"] = "0"  # tests need a clean DB

from app import auth  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Connector, User  # noqa: E402
from app.secrets import encrypt_secret  # noqa: E402
from app.signature import compute_signature  # noqa: E402

PASSWORD = "demo1234"
OPS_SECRET = "whsec_test_opsbridge"


@pytest.fixture(scope="session", autouse=True)
def _create_tables():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _clean(db):
    """Wipe all rows before each test so tests are independent."""
    for table in reversed(Base.metadata.sorted_tables):
        db.execute(table.delete())
    db.commit()
    yield


@pytest.fixture()
def client():
    return TestClient(app)


def make_user(db, email="admin@hub.demo", role="admin", name="Asha Admin"):
    u = User(email=email, full_name=name, role=role, hashed_password=auth.hash_password(PASSWORD))
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def auth_headers(client, db, email="admin@hub.demo", role="admin"):
    make_user(db, email=email, role=role)
    resp = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def make_source(db, name="OpsBridge Tickets", webhook_key="opsbridge", secret=OPS_SECRET,
                mapping=None, routes=None, retry_max_attempts=5, retry_base_seconds=0.01):
    c = Connector(
        name=name, kind="source", system_type="opsbridge", webhook_key=webhook_key,
        secret_encrypted=encrypt_secret(secret), mode="mock",
        mapping_json=mapping or [
            {"source": "ticket.title", "target": "title", "required": True},
            {"source": "ticket.priority", "target": "priority", "default": "medium"},
            {"target": "source_system", "transform": "static", "value": "opsbridge"},
        ],
        routes_json=routes if routes is not None else [],
        retry_max_attempts=retry_max_attempts, retry_base_seconds=retry_base_seconds,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def make_destination(db, name="CRM Sync", mode="mock", simulate_down=False, mock_fail_code=None,
                     endpoint_url="mock://crm", retry_max_attempts=5, retry_base_seconds=5.0):
    c = Connector(
        name=name, kind="destination", system_type="crm", mode=mode,
        endpoint_url=endpoint_url, simulate_down=simulate_down,
        mock_fail_code=mock_fail_code,
        retry_max_attempts=retry_max_attempts, retry_base_seconds=retry_base_seconds,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def sign(secret, raw_body: bytes, timestamp: str | None = None):
    import time

    ts = timestamp if timestamp is not None else str(int(time.time()))
    return ts, compute_signature(secret, ts, raw_body)


def sample_ticket(event_id="evt-1", title="Invoice total is wrong", event_type="ticket.created"):
    return {
        "event_id": event_id,
        "event_type": event_type,
        "ticket": {"id": 101, "title": title, "priority": "high", "category": "billing"},
    }
