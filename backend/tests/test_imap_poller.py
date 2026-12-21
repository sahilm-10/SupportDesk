from email.message import EmailMessage
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.models import Attachment, Message, Ticket
from app.services.imap_poller import parse_raw_email
from app.services.threading import DuplicateMessageError, ingest_incoming_email


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


def _build_email_bytes(
    *,
    sender: str,
    subject: str,
    body: str,
    message_id: str,
    in_reply_to: str | None = None,
    attachment_name: str | None = None,
    attachment_bytes: bytes = b"",
) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "support@company.local"
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    msg.set_content(body)
    if attachment_name:
        msg.add_attachment(
            attachment_bytes,
            maintype="text",
            subtype="plain",
            filename=attachment_name,
        )
    return msg.as_bytes()


def test_parse_and_ingest_email_with_attachment(
    db_session: Session, tmp_path: Path
) -> None:
    raw = _build_email_bytes(
        sender="Alice <alice@acme.com>",
        subject="Log file attached",
        body="Please see attached error log.",
        message_id="<imap-1@acme.com>",
        attachment_name="error.log",
        attachment_bytes=b"ERROR 500 at line 42",
    )

    parsed = parse_raw_email(raw)
    assert parsed.sender == "alice@acme.com"
    assert parsed.subject == "Log file attached"
    assert len(parsed.attachments) == 1

    ticket, msg, reason = ingest_incoming_email(
        db_session,
        sender=parsed.sender,
        subject=parsed.subject,
        body=parsed.body,
        message_id=parsed.message_id,
        attachments=parsed.attachments,
        storage_dir=str(tmp_path),
    )

    assert reason == "new_ticket"
    assert ticket.id == 1

    att = db_session.scalar(select(Attachment).where(Attachment.message_id == msg.id))
    assert att is not None
    assert att.file_name == "error.log"
    assert att.size == len(b"ERROR 500 at line 42")
    assert Path(att.storage_path).read_bytes() == b"ERROR 500 at line 42"


def test_two_emails_create_two_tickets_and_reply_joins_right_ticket(
    db_session: Session, tmp_path: Path
) -> None:
    e1 = parse_raw_email(
        _build_email_bytes(
            sender="alice@acme.com",
            subject="Issue A",
            body="First issue",
            message_id="<a-1@acme.com>",
        )
    )
    e2 = parse_raw_email(
        _build_email_bytes(
            sender="bob@globex.com",
            subject="Issue B",
            body="Second issue",
            message_id="<b-1@globex.com>",
        )
    )
    reply_a = parse_raw_email(
        _build_email_bytes(
            sender="alice@acme.com",
            subject="Re: Issue A",
            body="Follow up on A",
            message_id="<a-2@acme.com>",
            in_reply_to="<a-1@acme.com>",
        )
    )

    t1, _, _ = ingest_incoming_email(
        db_session,
        sender=e1.sender,
        subject=e1.subject,
        body=e1.body,
        message_id=e1.message_id,
        storage_dir=str(tmp_path),
    )
    t2, _, _ = ingest_incoming_email(
        db_session,
        sender=e2.sender,
        subject=e2.subject,
        body=e2.body,
        message_id=e2.message_id,
        storage_dir=str(tmp_path),
    )
    t_reply, _, reason = ingest_incoming_email(
        db_session,
        sender=reply_a.sender,
        subject=reply_a.subject,
        body=reply_a.body,
        message_id=reply_a.message_id,
        in_reply_to=reply_a.in_reply_to,
        storage_dir=str(tmp_path),
    )

    assert t1.id != t2.id
    assert t_reply.id == t1.id
    assert reason == "in_reply_to"
    assert len(db_session.scalars(select(Ticket)).all()) == 2
    assert len(db_session.scalars(select(Message)).all()) == 3

    with pytest.raises(DuplicateMessageError):
        ingest_incoming_email(
            db_session,
            sender=e1.sender,
            subject=e1.subject,
            body=e1.body,
            message_id=e1.message_id,
            storage_dir=str(tmp_path),
        )
