from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.models import AuditEvent, Client, Message, Ticket, TicketStatus
from app.services.threading import DuplicateMessageError, ingest_incoming_email


@pytest.fixture()
def db_session() -> Session:
    """Provide an isolated in-memory SQLite database session per test."""
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


def test_new_email_creates_ticket_and_audit_event(db_session: Session) -> None:
    client = Client(name="Acme Corp", email_domain="acme.com")
    db_session.add(client)
    db_session.commit()

    ticket, msg, reason = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Invoice export fails",
        body="Getting a 500 error.",
        message_id="<msg-1@acme.com>",
    )

    assert reason == "new_ticket"
    assert ticket.client_id == client.id
    assert ticket.status == TicketStatus.NEW.value
    assert msg.ticket_id == ticket.id
    assert msg.matched_by_subject is False

    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.ticket_id == ticket.id)
    ).all()
    assert len(events) == 1
    assert events[0].event_type == "ticket_created"


def test_duplicate_message_id_is_rejected(db_session: Session) -> None:
    ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="First email",
        body="Hello",
        message_id="<dup-1@acme.com>",
    )

    with pytest.raises(DuplicateMessageError):
        ingest_incoming_email(
            db_session,
            sender="alice@acme.com",
            subject="First email",
            body="Hello",
            message_id="<dup-1@acme.com>",
        )

    assert len(db_session.scalars(select(Ticket)).all()) == 1
    assert len(db_session.scalars(select(Message)).all()) == 1


def test_reply_with_in_reply_to_attaches_to_existing_ticket(db_session: Session) -> None:
    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Bug report",
        body="Initial report",
        message_id="<orig-1@acme.com>",
    )

    t2, msg2, reason = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Changed subject entirely",
        body="Follow-up details",
        message_id="<reply-1@acme.com>",
        in_reply_to="<orig-1@acme.com>",
    )

    assert reason == "in_reply_to"
    assert t2.id == t1.id
    assert msg2.matched_by_subject is False


def test_reply_with_references_header_attaches_to_existing_ticket(
    db_session: Session,
) -> None:
    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="API timeout",
        body="Initial report",
        message_id="<root-1@acme.com>",
    )

    t2, msg2, reason = ingest_incoming_email(
        db_session,
        sender="bob@acme.com",
        subject="Still timing out",
        body="Any update?",
        message_id="<reply-2@acme.com>",
        in_reply_to="<unseen-mid@acme.com>",
        references="<other@acme.com> <root-1@acme.com>",
    )

    assert reason == "references"
    assert t2.id == t1.id
    assert msg2.matched_by_subject is False


def test_re_subject_fallback_matches_recent_open_ticket_and_flags(
    db_session: Session,
) -> None:
    client = Client(name="Acme Corp", email_domain="acme.com")
    db_session.add(client)
    db_session.commit()

    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Dashboard slow",
        body="Takes 10s to load.",
        message_id="<slow-1@acme.com>",
    )

    t2, msg2, reason = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Re: Dashboard slow",
        body="Still happening today.",
        message_id="<slow-2@acme.com>",
    )

    assert reason == "subject_fallback"
    assert t2.id == t1.id
    assert msg2.matched_by_subject is True


def test_re_subject_fallback_ignores_tickets_older_than_14_days(
    db_session: Session,
) -> None:
    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Old issue",
        body="From 20 days ago.",
        message_id="<old-1@acme.com>",
    )
    t1.created_at = datetime.now(timezone.utc) - timedelta(days=20)
    db_session.commit()

    t2, msg2, reason = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Re: Old issue",
        body="Replying late without headers.",
        message_id="<old-2@acme.com>",
    )

    assert reason == "new_ticket"
    assert t2.id != t1.id
    assert msg2.matched_by_subject is False


def test_re_subject_fallback_ignores_closed_or_resolved_tickets(
    db_session: Session,
) -> None:
    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Resolved issue",
        body="Initial",
        message_id="<res-1@acme.com>",
    )
    t1.status = TicketStatus.CLOSED.value
    db_session.commit()

    t2, _, reason = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Re: Resolved issue",
        body="New email without headers",
        message_id="<res-2@acme.com>",
    )

    assert reason == "new_ticket"
    assert t2.id != t1.id


def test_re_subject_fallback_requires_same_sender(db_session: Session) -> None:
    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Access request",
        body="Need access",
        message_id="<acc-1@acme.com>",
    )

    t2, _, reason = ingest_incoming_email(
        db_session,
        sender="charlie@acme.com",
        subject="Re: Access request",
        body="Different sender without headers",
        message_id="<acc-2@acme.com>",
    )

    assert reason == "new_ticket"
    assert t2.id != t1.id


def test_client_reply_moves_waiting_on_client_back_to_in_progress(
    db_session: Session,
) -> None:
    t1, _, _ = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Need logs",
        body="Initial",
        message_id="<wait-1@acme.com>",
    )
    t1.status = TicketStatus.WAITING_ON_CLIENT.value
    db_session.commit()

    t2, _, reason = ingest_incoming_email(
        db_session,
        sender="alice@acme.com",
        subject="Re: Need logs",
        body="Here are the logs.",
        message_id="<wait-2@acme.com>",
        in_reply_to="<wait-1@acme.com>",
    )

    assert reason == "in_reply_to"
    assert t2.id == t1.id
    assert t2.status == TicketStatus.IN_PROGRESS.value

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.ticket_id == t1.id,
            AuditEvent.event_type == "status_changed",
        )
    ).all()
    assert len(events) == 1
    assert events[0].payload["old_status"] == TicketStatus.WAITING_ON_CLIENT.value
    assert events[0].payload["new_status"] == TicketStatus.IN_PROGRESS.value
