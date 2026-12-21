from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import Ticket
from app.schemas import TestEmailIn, TicketOut
from app.services.threading import DuplicateMessageError, ingest_incoming_email


def _ensure_schema() -> None:
    """Create missing tables and apply lightweight Day 2 column additions."""
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE messages "
                    "ADD COLUMN IF NOT EXISTS matched_by_subject BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )


@asynccontextmanager
async def lifespan(_: FastAPI):
    _ensure_schema()
    yield


app = FastAPI(title="Support Desk API", version="0.2.0", lifespan=lifespan)


def _to_ticket_out(
    ticket: Ticket,
    message_id: str | None = None,
    match_reason: str | None = None,
    matched_by_subject: bool = False,
) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        client_id=ticket.client_id,
        client_name=ticket.client.name if ticket.client else "Unassigned",
        subject=ticket.subject,
        status=ticket.status,
        priority=ticket.priority,
        category=ticket.category,
        message_id=message_id,
        match_reason=match_reason,
        matched_by_subject=matched_by_subject,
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
    """Ingest a fake email: deduplicate, thread into an existing ticket, or create a new one."""
    try:
        ticket, message, match_reason = ingest_incoming_email(
            db,
            sender=payload.sender,
            subject=payload.subject,
            body=payload.body,
            message_id=payload.message_id,
            in_reply_to=payload.in_reply_to,
            references=payload.references,
            sent_at=payload.sent_at,
        )
    except DuplicateMessageError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return _to_ticket_out(
        ticket,
        message_id=message.message_id,
        match_reason=match_reason,
        matched_by_subject=message.matched_by_subject,
    )


@app.get("/tickets", response_model=list[TicketOut])
def list_tickets(db: Session = Depends(get_db)) -> list[TicketOut]:
    tickets = db.scalars(select(Ticket).order_by(Ticket.id.desc())).all()
    return [_to_ticket_out(t) for t in tickets]
