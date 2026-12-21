from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import AuditEvent, Client, Message, Ticket, TicketStatus, utc_now
from app.schemas import TestEmailIn, TicketOut


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Support Desk API", version="0.1.0", lifespan=lifespan)


def _extract_domain(email: str) -> str:
    if "@" not in email:
        return ""
    return email.rsplit("@", 1)[1].strip().lower()


def _to_ticket_out(ticket: Ticket, message_id: str | None = None) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        client_id=ticket.client_id,
        client_name=ticket.client.name if ticket.client else "Unassigned",
        subject=ticket.subject,
        status=ticket.status,
        priority=ticket.priority,
        category=ticket.category,
        message_id=message_id,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/tickets/test-email",
    response_model=TicketOut,
    status_code=status.HTTP_201_CREATED,
)
def create_ticket_from_test_email(
    payload: TestEmailIn, db: Session = Depends(get_db)
) -> TicketOut:
    """Create a ticket, incoming message, and audit event from a fake email."""
    msg_id = payload.message_id or f"<{uuid4()}@test.local>"

    existing_msg = db.scalar(select(Message).where(Message.message_id == msg_id))
    if existing_msg is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate message_id: {msg_id}",
        )

    domain = _extract_domain(payload.sender)
    client = (
        db.scalar(select(Client).where(Client.email_domain == domain))
        if domain
        else None
    )

    ticket = Ticket(
        client_id=client.id if client else None,
        subject=payload.subject,
        status=TicketStatus.NEW.value,
    )
    db.add(ticket)
    db.flush()

    message = Message(
        ticket_id=ticket.id,
        direction="in",
        sender=payload.sender,
        message_id=msg_id,
        in_reply_to=payload.in_reply_to,
        references=payload.references,
        body=payload.body,
        sent_at=payload.sent_at or utc_now(),
    )
    db.add(message)

    audit = AuditEvent(
        ticket_id=ticket.id,
        actor="system",
        event_type="ticket_created",
        payload={
            "source": "test_email",
            "sender": payload.sender,
            "message_id": msg_id,
        },
    )
    db.add(audit)
    db.commit()
    db.refresh(ticket)

    return _to_ticket_out(ticket, message_id=message.message_id)


@app.get("/tickets", response_model=list[TicketOut])
def list_tickets(db: Session = Depends(get_db)) -> list[TicketOut]:
    tickets = db.scalars(select(Ticket).order_by(Ticket.id.desc())).all()
    return [_to_ticket_out(t) for t in tickets]
