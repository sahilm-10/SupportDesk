import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Client, User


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


def test_assign_status_change_and_notifications(client_api: TestClient) -> None:
    res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Cannot login",
            "body": "SSO redirects to 404.",
            "message_id": "<sso-1@acme.com>",
        },
    )
    assert res.status_code == 201
    ticket_id = res.json()["id"]

    # Member (id=2) sees 0 tickets before assignment; Agent (id=1) sees 1
    assert len(client_api.get("/tickets", params={"user_id": 2}).json()) == 0
    assert len(client_api.get("/tickets", params={"user_id": 1}).json()) == 1

    # Assign Alex (id=2) by Sarah (id=1)
    assign_res = client_api.post(
        f"/tickets/{ticket_id}/assign",
        json={"user_id": 2, "added_by": 1},
    )
    assert assign_res.status_code == 200
    detail = assign_res.json()
    assert len(detail["assignments"]) == 1
    assert detail["assignments"][0]["user_name"] == "Alex (Member)"

    # Member now sees the ticket and has 1 unread notification
    assert len(client_api.get("/tickets", params={"user_id": 2}).json()) == 1
    notifs = client_api.get("/notifications", params={"user_id": 2}).json()
    assert len(notifs) == 1
    assert notifs[0]["is_read"] is False

    # Mark notification read
    read_res = client_api.post(f"/notifications/{notifs[0]['id']}/read")
    assert read_res.status_code == 200
    assert read_res.json()["is_read"] is True

    # Change status to In progress
    status_res = client_api.patch(
        f"/tickets/{ticket_id}/status",
        json={"status": "In progress", "actor": "Sarah (Agent)"},
    )
    assert status_res.status_code == 200
    updated = status_res.json()
    assert updated["status"] == "In progress"
    event_types = [e["event_type"] for e in updated["audit_events"]]
    assert "ticket_created" in event_types
    assert "assigned" in event_types
    assert "status_changed" in event_types
