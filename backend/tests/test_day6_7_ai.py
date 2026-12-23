import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import AIRun, Client, Ticket, User
from app.services.ai_service import TriageOutput, validate_with_single_retry


@pytest.fixture(autouse=True)
def _use_mock_ai_in_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_triage_suggests_without_auto_applying_then_human_confirms(
    client_api: TestClient,
) -> None:
    res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Invoice billing charge failed",
            "body": "We were charged twice on our monthly invoice.",
            "message_id": "<ai-tri-1@acme.com>",
        },
    )
    assert res.status_code == 201
    ticket = res.json()
    # AI never auto-applies category, priority, or assignment
    assert ticket["category"] is None
    assert ticket["priority"] is None
    assert ticket["assignees"] == []

    detail = client_api.get(f"/tickets/{ticket['id']}").json()
    triage = detail["latest_triage"]
    assert triage is not None
    assert triage["available"] is True
    assert triage["category"] == "Billing"
    assert triage["priority"] == "high"
    assert 0.0 <= triage["confidence"] <= 1.0

    # Human accepts suggestion
    confirm = client_api.post(
        f"/tickets/{ticket['id']}/ai/triage/confirm",
        json={
            "category": triage["category"],
            "priority": triage["priority"],
            "assignee_id": triage["suggested_assignee_id"],
            "actor_id": 1,
            "accepted_as_suggested": True,
        },
    )
    assert confirm.status_code == 200
    confirmed = confirm.json()
    assert confirmed["category"] == "Billing"
    assert confirmed["priority"] == "high"
    assert len(confirmed["assignments"]) == 1
    assert any(e["event_type"] == "ai_triage_accepted" for e in confirmed["audit_events"])


def test_pydantic_validation_retries_once_and_falls_back_on_second_failure() -> None:
    attempts = {"count": 0}

    def bad_then_good(_hint: str):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return json.dumps({"category": "InvalidCat", "priority": "high", "confidence": 0.9}), "gpt-4o-mini", 10, 10
        return json.dumps({"category": "Bug", "priority": "high", "confidence": 0.9}), "gpt-4o-mini", 10, 10

    parsed, _, tokens, _ = validate_with_single_retry(TriageOutput, bad_then_good)
    assert attempts["count"] == 2
    assert parsed is not None
    assert parsed.category == "Bug"
    assert tokens == 40

    def always_bad(_hint: str):
        return "not-json", "gpt-4o-mini", 5, 5

    failed, _, _, _ = validate_with_single_retry(TriageOutput, always_bad)
    assert failed is None


def test_summary_and_reply_draft_do_not_send_automatically(
    client_api: TestClient,
) -> None:
    t_res = client_api.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Login 500 error",
            "body": "Cannot sign in since morning.",
            "message_id": "<ai-sum-1@acme.com>",
        },
    )
    ticket_id = t_res.json()["id"]

    # Add an internal comment that must NOT leak into client draft
    client_api.post(
        f"/tickets/{ticket_id}/comments",
        json={"author_id": 2, "body": "SECRET INTERNAL NOTE: Bob broke SSO."},
    )

    sum_res = client_api.post(f"/tickets/{ticket_id}/ai/summary")
    assert sum_res.status_code == 200
    sum_data = sum_res.json()
    assert sum_data["available"] is True
    assert sum_data["label"] == "AI summary; verify before acting."
    assert len(sum_data["summary"]) > 0

    for tone in ("brief", "moderate", "detailed"):
        draft_res = client_api.post(
            f"/tickets/{ticket_id}/ai/draft",
            json={"tone": tone},
        )
        assert draft_res.status_code == 200
        draft_data = draft_res.json()
        assert draft_data["available"] is True
        assert draft_data["tone"] == tone
        assert "SECRET INTERNAL NOTE" not in draft_data["draft"]

    # Verify nothing was sent automatically
    detail = client_api.get(f"/tickets/{ticket_id}").json()
    assert len(detail["messages"]) == 1
    assert detail["status"] == "New"
