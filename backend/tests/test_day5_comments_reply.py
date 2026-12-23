import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Client, MailboxSetting, User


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


def test_internal_comment_is_stored_separately_and_audited(
    client_api: TestClient,
) -> None:
    res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Export error",
            "body": "Getting 500 on export.",
            "message_id": "<exp-1@acme.com>",
        },
    )
    ticket_id = res.json()["id"]

    comment_res = client_api.post(
        f"/tickets/{ticket_id}/comments",
        json={"author_id": 2, "body": "Internal note: check PDF worker logs."},
    )
    assert comment_res.status_code == 200
    detail = comment_res.json()

    assert len(detail["comments"]) == 1
    assert detail["comments"][0]["author_name"] == "Alex (Member)"
    assert detail["comments"][0]["body"] == "Internal note: check PDF worker logs."
    # Internal comments never go into client messages
    assert len(detail["messages"]) == 1

    event_types = [e["event_type"] for e in detail["audit_events"]]
    assert "internal_comment_added" in event_types


def test_client_reply_stores_outbound_message_updates_status_and_threads_next_reply(
    client_api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_smtp: dict = {}

    def fake_send_smtp_email(**kwargs):
        captured_smtp.update(kwargs)
        return "sent"

    monkeypatch.setattr("app.main.send_smtp_email", fake_send_smtp_email)

    t_res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Invoice timeout",
            "body": "Page times out.",
            "message_id": "<inv-1@acme.com>",
        },
    )
    ticket_id = t_res.json()["id"]

    reply_res = client_api.post(
        f"/tickets/{ticket_id}/reply",
        json={
            "author_id": 1,
            "body": "Hi Alice, could you share the invoice ID?",
            "set_waiting_on_client": True,
        },
    )
    assert reply_res.status_code == 200
    detail = reply_res.json()

    assert detail["status"] == "Waiting on client"
    assert len(detail["messages"]) == 2
    out_msg = detail["messages"][1]
    assert out_msg["direction"] == "out"
    assert out_msg["in_reply_to"] == "<inv-1@acme.com>"

    # Verify SMTP was called with proper threading headers
    assert captured_smtp["to_email"] == "alice@acme.com"
    assert captured_smtp["in_reply_to"] == "<inv-1@acme.com>"
    assert "<inv-1@acme.com>" in captured_smtp["references"]

    # Client replies to our outbound Message-ID -> threads back & moves to In progress
    follow_up = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Re: Invoice timeout",
            "body": "It is INV-902.",
            "message_id": "<inv-2@acme.com>",
            "in_reply_to": out_msg["message_id"],
        },
    )
    assert follow_up.status_code == 201
    assert follow_up.json()["id"] == ticket_id
    assert follow_up.json()["status"] == "In progress"

    # Audit endpoint filters by event_type and actor
    audit_replies = client_api.get(
        f"/tickets/{ticket_id}/audit", params={"event_type": "client_reply_sent"}
    ).json()
    assert len(audit_replies) == 1
    assert audit_replies[0]["actor"] == "Jordan (Admin)"

    # Append-only: no DELETE or PUT/PATCH on audit
    assert client_api.delete(f"/tickets/{ticket_id}/audit").status_code == 405
