from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TEST_DIR = tempfile.mkdtemp(prefix="medtrace-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TEST_DIR) / 'test.db'}"
os.environ["JWT_SECRET"] = "test-secret-key-with-at-least-32-characters-for-hs256"
os.environ["CURSOR_SECRET"] = "test-cursor-secret-key-with-at-least-32-characters"
os.environ["SEED_DEMO"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import PatientGrant, User  # noqa: E402
from app.security import create_access_token  # noqa: E402

import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from load_database import add_synthetic, make_concepts, seed_users_and_grants  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def prepared_database():
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        make_concepts(db)
        add_synthetic(db)
        seed_users_and_grants(db)
        clinician = db.query(User).filter_by(username="clinician").one()
        if not db.query(PatientGrant).filter_by(subject_id="limited").first():
            db.add(PatientGrant(subject_id="limited", patient_id="P-SYNTH-0002", purpose="clinical_care"))
            db.add(User(username="limited", display_name="受限医生", password_hash=clinician.password_hash,
                        role="clinician", permissions=clinician.permissions, purposes=["clinical_care"]))
            db.commit()
    finally:
        db.close()
    yield
    engine.dispose()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, username: str = "clinician", password: str = "clinician123") -> dict:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}", "X-Purpose": "clinical_care"}


@pytest.fixture()
def headers(client):
    return login(client)


@pytest.fixture()
def limited_headers():
    token = create_access_token("limited", "clinician")
    return {"Authorization": f"Bearer {token}", "X-Purpose": "clinical_care"}
