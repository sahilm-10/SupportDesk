from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Attachment, AuditEvent, Client, Message, Ticket, TicketStatus, utc_now


class DuplicateMessageError(Exception):
    """Raised when an incoming email's Message-ID has already been stored."""


def extract_domain(email: str) -> str:
    """Extract lowercase domain from an email address."""
    if "@" not in email:
        return ""
    return email.rsplit("@", 1)[1].strip().lower()


def parse_references(references: str | None) -> list[str]:
    """Split a References email header into individual message IDs."""
    if not references:
        return []
    return [token.strip() for token in references.split() if token.strip()]


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def find_matching_ticket(
    db: Session,
    *,
    sender: str,
    client_id: int | None,
    subject: str,
    in_reply_to: str | None,
    references: str | None,
    now: datetime,
) -> tuple[Ticket | None, str]:
    """Apply threading rules in order: In-Reply-To -> References -> 14-day Re: fallback."""
    if in_reply_to and in_reply_to.strip():
        parent_msg = db.scalar(
            select(Message).where(Message.message_id == in_reply_to.strip())
        )
        if parent_msg is not None:
            return parent_msg.ticket, "in_reply_to"

    ref_ids = parse_references(references)
    if ref_ids:
        ref_msg = db.scalar(
            select(Message)
            .where(Message.message_id.in_(ref_ids))
            .order_by(Message.id.desc())
        )
        if ref_msg is not None:
            return ref_msg.ticket, "references"

    if subject.lstrip().lower().startswith("re:"):
        cutoff = _ensure_utc(now) - timedelta(days=14)
        client_filter = (
            Ticket.client_id.is_(None)
            if client_id is None
            else Ticket.client_id == client_id
        )
        candidate = db.scalar(
            select(Ticket)
            .join(Message, Message.ticket_id == Ticket.id)
            .where(
                client_filter,
                Ticket.status.notin_(
                    [TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value]
                ),
                Ticket.created_at >= cutoff,
                func.lower(Message.sender) == sender.strip().lower(),
            )
            .order_by(Ticket.id.desc())
        )
        if candidate is not None:
            return candidate, "subject_fallback"

    return None, "new_ticket"


def _save_attachments(
    db: Session,
    *,
    ticket_id: int,
    message_id_pk: int,
    attachments: list[dict] | None,
    storage_dir: str,
) -> None:
    if not attachments:
        return
    ticket_dir = Path(storage_dir) / f"ticket_{ticket_id}"
    ticket_dir.mkdir(parents=True, exist_ok=True)
    for item in attachments:
        raw_name = Path(item["file_name"]).name or "attachment.bin"
        content: bytes = item["content_bytes"]
        dest = ticket_dir / f"{uuid4().hex[:8]}_{raw_name}"
        dest.write_bytes(content)
        db.add(
            Attachment(
                message_id=message_id_pk,
                file_name=raw_name,
                size=len(content),
                storage_path=str(dest),
            )
        )


def ingest_incoming_email(
    db: Session,
    *,
    sender: str,
    subject: str,
    body: str,
    message_id: str | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
    sent_at: datetime | None = None,
    attachments: list[dict] | None = None,
    storage_dir: str = "storage",
) -> tuple[Ticket, Message, str]:
    """Ingest an incoming email: deduplicate, thread into a ticket, save attachments, and log audit events."""
    msg_id = (message_id or f"<{uuid4()}@test.local>").strip()
    existing_msg = db.scalar(select(Message).where(Message.message_id == msg_id))
    if existing_msg is not None:
        raise DuplicateMessageError(f"Duplicate message_id: {msg_id}")

    now = utc_now()
    domain = extract_domain(sender)
    client = (
        db.scalar(select(Client).where(Client.email_domain == domain))
        if domain
        else None
    )
    client_id = client.id if client else None

    ticket, match_reason = find_matching_ticket(
        db,
        sender=sender,
        client_id=client_id,
        subject=subject,
        in_reply_to=in_reply_to,
        references=references,
        now=now,
    )

    is_new_ticket = ticket is None
    if is_new_ticket:
        ticket = Ticket(
            client_id=client_id,
            subject=subject,
            status=TicketStatus.NEW.value,
        )
        db.add(ticket)
        db.flush()

    matched_by_subject = match_reason == "subject_fallback"
    message = Message(
        ticket_id=ticket.id,
        direction="in",
        sender=sender,
        message_id=msg_id,
        in_reply_to=in_reply_to,
        references=references,
        body=body,
        matched_by_subject=matched_by_subject,
        sent_at=sent_at or now,
    )
    db.add(message)
    db.flush()
    _save_attachments(
        db,
        ticket_id=ticket.id,
        message_id_pk=message.id,
        attachments=attachments,
        storage_dir=storage_dir,
    )

    if is_new_ticket:
        db.add(
            AuditEvent(
                ticket_id=ticket.id,
                actor="system",
                event_type="ticket_created",
                payload={
                    "source": "email",
                    "sender": sender,
                    "message_id": msg_id,
                },
            )
        )
    else:
        db.add(
            AuditEvent(
                ticket_id=ticket.id,
                actor="system",
                event_type="email_received",
                payload={
                    "sender": sender,
                    "message_id": msg_id,
                    "match_reason": match_reason,
                    "matched_by_subject": matched_by_subject,
                },
            )
        )
        if ticket.status == TicketStatus.WAITING_ON_CLIENT.value:
            old_status = ticket.status
            ticket.status = TicketStatus.IN_PROGRESS.value
            db.add(
                AuditEvent(
                    ticket_id=ticket.id,
                    actor="system",
                    event_type="status_changed",
                    payload={
                        "old_status": old_status,
                        "new_status": ticket.status,
                        "reason": "client_reply",
                    },
                )
            )

    db.commit()
    db.refresh(ticket)
    db.refresh(message)
    return ticket, message, match_reason
