import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Client, User
from app.services.auth import hash_password


@pytest.fixture(autouse=True)
def _mock_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "mock")


@pytest.fixture()
def client_api() -> TestClient:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    pw = hash_password("password123")
    with TestingSession() as db:
        db.add_all(
            [
                User(name="Jordan (Admin)", email="jordan@supportdesk.local", password_hash=pw, role="admin", can_reply=True),
                User(name="Alex (Member)", email="alex@supportdesk.local", password_hash=pw, role="member", can_reply=False),
                Client(name="Acme Corp", email_domain="acme.com"),
            ]
        )
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_login_me_and_token_spoof_protection(client_api: TestClient) -> None:
    # Bad password -> 401
    bad = client_api.post(
        "/auth/login",
        json={"email": "alex@supportdesk.local", "password": "wrong"},
    )
    assert bad.status_code == 401

    # Valid member login
    login_res = client_api.post(
        "/auth/login",
        json={"email": "alex@supportdesk.local", "password": "password123"},
    )
    assert login_res.status_code == 200
    member_token = login_res.json()["access_token"]
    assert login_res.json()["user"]["role"] == "member"

    # /auth/me requires valid token
    assert client_api.get("/auth/me").status_code == 401
    me_res = client_api.get(
        "/auth/me", headers={"Authorization": f"Bearer {member_token}"}
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "alex@supportdesk.local"

    # Create a ticket (unassigned)
    t_res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Auth check",
            "body": "Testing RBAC.",
            "message_id": "<auth-1@acme.com>",
        },
    )
    ticket_id = t_res.json()["id"]

    # Member token cannot spoof ?user_id=1 to read unassigned ticket
    spoof = client_api.get(
        f"/tickets/{ticket_id}",
        params={"user_id": 1},
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert spoof.status_code == 403

    # Admin logs in, creates a new user with custom password, and that user logs in
    admin_token = client_api.post(
        "/auth/login",
        json={"email": "jordan@supportdesk.local", "password": "password123"},
    ).json()["access_token"]

    create_res = client_api.post(
        "/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "name": "Maya (Member)",
            "email": "maya@supportdesk.local",
            "password": "secret999",
            "role": "member",
            "can_reply": True,
        },
    )
    assert create_res.status_code == 201

    maya_login = client_api.post(
        "/auth/login",
        json={"email": "maya@supportdesk.local", "password": "secret999"},
    )
    assert maya_login.status_code == 200
    assert maya_login.json()["user"]["can_reply"] is True
