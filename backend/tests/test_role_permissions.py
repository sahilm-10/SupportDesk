import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Client, MailboxSetting, User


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

    with TestingSession() as db:
        db.add_all(
            [
                User(name="Jordan (Admin)", email="jordan@supportdesk.local", role="admin", can_reply=True),
                User(name="Alex (Member)", email="alex@supportdesk.local", role="member", can_reply=False),
                Client(name="Acme Corp", email_domain="acme.com"),
                MailboxSetting(),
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


def test_member_restrictions_and_admin_permissions(client_api: TestClient) -> None:
    res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Cannot export PDF",
            "body": "500 error on export",
            "message_id": "<role-1@acme.com>",
        },
    )
    ticket_id = res.json()["id"]

    # Member (id=2) cannot view unassigned ticket detail
    assert client_api.get(f"/tickets/{ticket_id}", params={"user_id": 2}).status_code == 403

    # Member cannot assign, change status, confirm triage, view audit, or change mailbox settings
    assert client_api.post(f"/tickets/{ticket_id}/assign", json={"user_id": 2, "added_by": 2}).status_code == 403
    assert client_api.patch(f"/tickets/{ticket_id}/status", json={"status": "In progress", "actor": "Alex", "actor_id": 2}).status_code == 403
    assert client_api.post(f"/tickets/{ticket_id}/ai/triage/confirm", json={"category": "Bug", "priority": "high", "assignee_id": 2, "actor_id": 2}).status_code == 403
    assert client_api.get(f"/tickets/{ticket_id}/audit", params={"user_id": 2}).status_code == 403
    assert client_api.put("/settings/mailbox", params={"user_id": 2}, json={"imap_host": "imap.test"}).status_code == 403

    # Admin (id=1) assigns Member (id=2) -> Member can now view ticket and comment, but still cannot reply
    assert client_api.post(f"/tickets/{ticket_id}/assign", json={"user_id": 2, "added_by": 1}).status_code == 200
    assert client_api.get(f"/tickets/{ticket_id}", params={"user_id": 2}).status_code == 200
    assert client_api.post(f"/tickets/{ticket_id}/comments", json={"author_id": 2, "body": "Looking into it"}).status_code == 200
    assert client_api.post(f"/tickets/{ticket_id}/reply", json={"author_id": 2, "body": "Trying to reply"}).status_code == 403

    # Admin (id=1) grants can_reply=True to Member (id=2) -> Member can now reply
    assert client_api.patch("/users/2", params={"actor_id": 1}, json={"can_reply": True}).status_code == 200
    assert client_api.post(f"/tickets/{ticket_id}/reply", json={"author_id": 2, "body": "Permitted reply"}).status_code == 200

    # Admin views audit log -> audit_viewed is logged
    audit = client_api.get(f"/tickets/{ticket_id}/audit", params={"user_id": 1}).json()
    assert any(e["event_type"] == "audit_viewed" for e in audit)
