from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Attachment, Client, Project, ProjectMember, User
from app.services.threading import ingest_incoming_email


@pytest.fixture(autouse=True)
def _mock_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "mock")


@pytest.fixture()
def client_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as db:
        admin = User(name="Jordan (Admin)", email="jordan@supportdesk.local", role="admin", can_reply=True)
        lead = User(name="Maya (Lead)", email="maya@supportdesk.local", role="lead", can_reply=True)
        m_in = User(name="Alex (Member)", email="alex@supportdesk.local", role="member", can_reply=False)
        m_out = User(name="Priya (Member)", email="priya@supportdesk.local", role="member", can_reply=False)
        c1 = Client(name="Acme Corp", email_domain="acme.com")
        c2 = Client(name="Globex", email_domain="globex.com")
        db.add_all([admin, lead, m_in, m_out, c1, c2])
        db.flush()
        proj = Project(client_id=c1.id, name="Billing Portal", lead_id=lead.id)
        db.add(proj)
        db.flush()
        db.add(ProjectMember(project_id=proj.id, user_id=m_in.id))
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc, TestingSession, tmp_path
    app.dependency_overrides.clear()


def test_attachment_open_and_download_preserves_format(client_api) -> None:
    tc, TestingSession, tmp_path = client_api
    with TestingSession() as db:
        ticket, msg, _ = ingest_incoming_email(
            db,
            sender="alice@acme.com",
            subject="PDF invoice attached",
            body="Please check attached PDF.",
            message_id="<att-1@acme.com>",
            attachments=[{"file_name": "invoice.pdf", "content_bytes": b"%PDF-1.4 sample"}],
            storage_dir=str(tmp_path),
        )
        att = db.scalar(select(Attachment).where(Attachment.message_id == msg.id))
        assert att is not None
        att_id = att.id

    inline_res = tc.get(f"/attachments/{att_id}")
    assert inline_res.status_code == 200
    assert inline_res.headers["content-type"].startswith("application/pdf")
    assert "inline" in inline_res.headers["content-disposition"]
    assert inline_res.content == b"%PDF-1.4 sample"

    dl_res = tc.get(f"/attachments/{att_id}", params={"download": "true"})
    assert dl_res.status_code == 200
    assert "attachment" in dl_res.headers["content-disposition"]
    assert "invoice.pdf" in dl_res.headers["content-disposition"]


def test_client_filter_and_admin_to_lead_to_project_member_flow(client_api) -> None:
    tc, _, _ = client_api

    t1 = tc.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Acme billing bug",
            "body": "First message.",
            "message_id": "<flow-1@acme.com>",
        },
    ).json()["id"]
    tc.post(
        "/tickets/test-email",
        json={
            "sender": "bob@globex.com",
            "subject": "Globex API bug",
            "body": "Other client.",
            "message_id": "<flow-2@globex.com>",
        },
    )

    # Filter by Acme Corp (client_id=1)
    acme_tickets = tc.get("/tickets", params={"client_id": 1}).json()
    assert len(acme_tickets) == 1
    assert acme_tickets[0]["id"] == t1

    # Thread a second reply and verify draft uses the latest thread context
    tc.post(
        "/tickets/test-email",
        json={
            "sender": "alice@acme.com",
            "subject": "Re: Acme billing bug",
            "body": "Invoice #INV-999 still fails.",
            "message_id": "<flow-3@acme.com>",
            "in_reply_to": "<flow-1@acme.com>",
        },
    )
    draft = tc.post(f"/tickets/{t1}/ai/draft", json={"tone": "moderate"}).json()
    assert "INV-999" in draft["draft"]

    # Admin (id=1) assigns ticket to Project #1 -> routes to Maya (Lead, id=2)
    routed = tc.post(
        f"/tickets/{t1}/assign-project",
        json={"project_id": 1, "actor_id": 1},
    ).json()
    assert routed["project_name"] == "Billing Portal"
    assert routed["assignments"][0]["user_id"] == 2

    # Lead (id=2) cannot assign Priya (id=4, not in Billing Portal)
    bad_assign = tc.post(
        f"/tickets/{t1}/assign",
        json={"user_id": 4, "added_by": 2},
    )
    assert bad_assign.status_code == 400

    # Lead (id=2) assigns Alex (id=3, in Billing Portal) -> succeeds
    ok_assign = tc.post(
        f"/tickets/{t1}/assign",
        json={"user_id": 3, "added_by": 2},
    )
    assert ok_assign.status_code == 200
    assert ok_assign.json()["assignments"][0]["user_id"] == 3

    # Non-admin (id=2) cannot edit project team members
    assert tc.put("/projects/1", params={"actor_id": 2}, json={"member_ids": [3, 4]}).status_code == 403

    # Admin (id=1) adds Priya (id=4) and removes Alex (id=3) -> Lead can now assign Priya
    upd = tc.put("/projects/1", params={"actor_id": 1}, json={"member_ids": [4]})
    assert upd.status_code == 200
    assert upd.json()["member_ids"] == [4]
    assert tc.post(f"/tickets/{t1}/assign", json={"user_id": 4, "added_by": 2}).status_code == 200

    # Duplicate project name for same client -> 409 Conflict
    dup_proj = tc.post(
        "/projects",
        params={"actor_id": 1},
        json={"client_id": 1, "name": "billing portal", "lead_id": 2, "member_ids": []},
    )
    assert dup_proj.status_code == 409

    # Non-lead user cannot be set as project lead -> 400
    bad_lead = tc.post(
        "/projects",
        params={"actor_id": 1},
        json={"client_id": 1, "name": "Data Sync", "lead_id": 3, "member_ids": []},
    )
    assert bad_lead.status_code == 400

    # Unassigned-domain ticket gets client_id synced when assigned to a project
    t_unassigned = tc.post(
        "/tickets/test-email",
        json={
            "sender": "guest@gmail.com",
            "subject": "Unknown domain ticket",
            "body": "Need help",
            "message_id": "<unassigned-1@gmail.com>",
        },
    ).json()["id"]
    routed_u = tc.post(
        f"/tickets/{t_unassigned}/assign-project",
        json={"project_id": 1, "actor_id": 1},
    ).json()
    assert routed_u["client_name"] == "Acme Corp"
    assert routed_u["project_name"] == "Billing Portal"

    # Lead (id=2) can grant can_reply to Member (id=3) but cannot change roles
    assert tc.patch("/users/3", params={"actor_id": 2}, json={"can_reply": True}).status_code == 200
    assert tc.patch("/users/3", params={"actor_id": 2}, json={"role": "admin"}).status_code == 403

    # Priority can be changed while open, then locked once Resolved
    p_res = tc.patch(
        f"/tickets/{t1}/priority",
        json={"priority": "urgent", "actor": "Maya", "actor_id": 2},
    )
    assert p_res.status_code == 200
    assert p_res.json()["priority"] == "urgent"

    assert tc.patch(f"/tickets/{t1}/status", json={"status": "Resolved", "actor": "Maya", "actor_id": 2}).status_code == 200
    p_locked = tc.patch(
        f"/tickets/{t1}/priority",
        json={"priority": "low", "actor": "Maya", "actor_id": 2},
    )
    assert p_locked.status_code == 400
