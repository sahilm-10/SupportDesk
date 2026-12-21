import asyncio
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import (
    AIRun,
    Assignment,
    AuditEvent,
    Client,
    Comment,
    MailboxSetting,
    Message,
    Notification,
    Ticket,
    TicketStatus,
    User,
    utc_now,
)
from app.schemas import (
    AIDraftIn,
    AIDraftOut,
    AISummaryOut,
    AITriageConfirmIn,
    AITriageSuggestionOut,
    AssignIn,
    AssignmentOut,
    AuditEventOut,
    ClientOut,
    ClientReplyIn,
    CommentCreateIn,
    CommentOut,
    MailboxSettingIn,
    MailboxSettingOut,
    NotificationOut,
    StatusUpdateIn,
    TestEmailIn,
    TicketDetailOut,
    TicketOut,
    UserOut,
)
from app.services.ai_service import run_reply_draft, run_summary, run_triage
from app.services.imap_poller import poll_mailbox_once, test_imap_connection
from app.services.smtp_sender import send_smtp_email
from app.services.threading import DuplicateMessageError, ingest_incoming_email


def _ensure_schema_and_seed() -> None:
    """Create tables, apply Day 2/3 schema updates, and seed starter users/clients."""
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE messages "
                    "ADD COLUMN IF NOT EXISTS matched_by_subject BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE mailbox_settings "
                    "ADD COLUMN IF NOT EXISTS smtp_host VARCHAR(255) NOT NULL DEFAULT ''"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE mailbox_settings "
                    "ADD COLUMN IF NOT EXISTS smtp_port INTEGER NOT NULL DEFAULT 587"
                )
            )

    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)) is None:
            db.add_all(
                [
                    User(name="Sarah (Agent)", email="sarah@supportdesk.local", role="agent"),
                    User(name="Alex (Member)", email="alex@supportdesk.local", role="member"),
                    User(name="Priya (Member)", email="priya@supportdesk.local", role="member"),
                    User(name="Jordan (Admin)", email="jordan@supportdesk.local", role="admin"),
                ]
            )
        if db.scalar(select(Client.id).limit(1)) is None:
            db.add_all(
                [
                    Client(name="Acme Corp", email_domain="acme.com"),
                    Client(name="Globex", email_domain="globex.com"),
                ]
            )
        if db.scalar(select(MailboxSetting.id).limit(1)) is None:
            db.add(MailboxSetting())
        db.commit()


async def _poller_loop() -> None:
    while True:
        await asyncio.sleep(settings.imap_poll_seconds)
        with SessionLocal() as db:
            setting = db.scalar(select(MailboxSetting).limit(1))
            if setting and setting.enabled:
                await asyncio.to_thread(poll_mailbox_once, db, settings.storage_dir)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _ensure_schema_and_seed()
    task = asyncio.create_task(_poller_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Support Desk API", version="0.4.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _ticket_assignees(db: Session, ticket: Ticket) -> list[UserOut]:
    user_ids = [a.user_id for a in ticket.assignments]
    if not user_ids:
        return []
    users = db.scalars(select(User).where(User.id.in_(user_ids))).all()
    return [UserOut.model_validate(u) for u in users]


def _to_ticket_out(
    db: Session,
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
        assignees=_ticket_assignees(db, ticket),
        message_id=message_id,
        match_reason=match_reason,
        matched_by_subject=matched_by_subject,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)) -> list[UserOut]:
    return [UserOut.model_validate(u) for u in db.scalars(select(User).order_by(User.id)).all()]


@app.get("/clients", response_model=list[ClientOut])
def list_clients(db: Session = Depends(get_db)) -> list[ClientOut]:
    return [ClientOut.model_validate(c) for c in db.scalars(select(Client).order_by(Client.id)).all()]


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
            storage_dir=settings.storage_dir,
        )
    except DuplicateMessageError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if match_reason == "new_ticket":
        run_triage(db, ticket)

    return _to_ticket_out(
        db,
        ticket,
        message_id=message.message_id,
        match_reason=match_reason,
        matched_by_subject=message.matched_by_subject,
    )


@app.get("/tickets", response_model=list[TicketOut])
def list_tickets(
    tab: str = Query(default="all", pattern="^(all|open|my)$"),
    user_id: int | None = None,
    client_id: int | None = None,
    ticket_status: str | None = Query(default=None, alias="status"),
    assignee_id: int | None = None,
    db: Session = Depends(get_db),
) -> list[TicketOut]:
    stmt = select(Ticket)
    if tab == "open":
        stmt = stmt.where(
            Ticket.status.notin_([TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value])
        )
    elif tab == "my" and user_id is not None:
        stmt = stmt.join(Assignment, Assignment.ticket_id == Ticket.id).where(
            Assignment.user_id == user_id
        )

    if client_id is not None:
        stmt = stmt.where(Ticket.client_id == client_id)
    if ticket_status:
        stmt = stmt.where(Ticket.status == ticket_status)
    if assignee_id is not None:
        stmt = stmt.where(
            Ticket.id.in_(select(Assignment.ticket_id).where(Assignment.user_id == assignee_id))
        )

    # Role-based restriction: members only see tickets assigned to them
    if user_id is not None:
        current_user = db.get(User, user_id)
        if current_user and current_user.role == "member":
            stmt = stmt.where(
                Ticket.id.in_(select(Assignment.ticket_id).where(Assignment.user_id == user_id))
            )

    tickets = db.scalars(stmt.order_by(Ticket.id.desc())).all()
    return [_to_ticket_out(db, t) for t in tickets]


@app.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
def get_ticket_detail(ticket_id: int, db: Session = Depends(get_db)) -> TicketDetailOut:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    users_by_id = {u.id: u.name for u in db.scalars(select(User)).all()}
    assignments = [
        AssignmentOut(
            id=a.id,
            user_id=a.user_id,
            user_name=users_by_id.get(a.user_id, f"User #{a.user_id}"),
            added_by=a.added_by,
            added_at=a.added_at,
        )
        for a in ticket.assignments
    ]

    comments = [
        CommentOut(
            id=c.id,
            author_id=c.author_id,
            author_name=users_by_id.get(c.author_id, f"User #{c.author_id}"),
            body=c.body,
            created_at=c.created_at,
        )
        for c in sorted(ticket.comments, key=lambda c: c.created_at)
    ]

    latest_triage_run = db.scalar(
        select(AIRun)
        .where(AIRun.ticket_id == ticket_id, AIRun.feature == "triage")
        .order_by(AIRun.id.desc())
        .limit(1)
    )
    latest_triage: AITriageSuggestionOut | None = None
    if latest_triage_run is not None:
        out = latest_triage_run.output or {}
        if "error" in out:
            latest_triage = AITriageSuggestionOut(
                available=False,
                message=out["error"],
                model=latest_triage_run.model,
            )
        else:
            sug_id = out.get("suggested_assignee_id")
            latest_triage = AITriageSuggestionOut(
                available=True,
                category=out.get("category"),
                priority=out.get("priority"),
                suggested_assignee_id=sug_id,
                suggested_assignee_name=users_by_id.get(sug_id) if sug_id else None,
                confidence=out.get("confidence"),
                model=latest_triage_run.model,
            )

    base = _to_ticket_out(db, ticket)
    return TicketDetailOut(
        **base.model_dump(),
        messages=sorted(ticket.messages, key=lambda m: m.sent_at),
        comments=comments,
        assignments=assignments,
        audit_events=sorted(ticket.audit_events, key=lambda e: e.created_at),
        latest_triage=latest_triage,
    )


@app.post("/tickets/{ticket_id}/ai/triage", response_model=AITriageSuggestionOut)
def trigger_ai_triage(
    ticket_id: int, db: Session = Depends(get_db)
) -> AITriageSuggestionOut:
    """Run AI triage suggestion (never auto-applies)."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    result, run = run_triage(db, ticket)
    if result is None:
        return AITriageSuggestionOut(
            available=False, message="AI suggestion unavailable.", model=run.model
        )
    assignee = (
        db.get(User, result.suggested_assignee_id)
        if result.suggested_assignee_id
        else None
    )
    return AITriageSuggestionOut(
        available=True,
        category=result.category,
        priority=result.priority,
        suggested_assignee_id=result.suggested_assignee_id,
        suggested_assignee_name=assignee.name if assignee else None,
        confidence=result.confidence,
        model=run.model,
    )


@app.post("/tickets/{ticket_id}/ai/triage/confirm", response_model=TicketDetailOut)
def confirm_ai_triage(
    ticket_id: int, payload: AITriageConfirmIn, db: Session = Depends(get_db)
) -> TicketDetailOut:
    """Human confirms or changes AI triage suggestion."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    actor = db.get(User, payload.actor_id)
    actor_name = actor.name if actor else f"user:{payload.actor_id}"

    ticket.category = payload.category
    ticket.priority = payload.priority

    if payload.assignee_id is not None:
        assignee = db.get(User, payload.assignee_id)
        if assignee is not None:
            existing = db.scalar(
                select(Assignment).where(
                    Assignment.ticket_id == ticket_id,
                    Assignment.user_id == payload.assignee_id,
                )
            )
            if existing is None:
                db.add(
                    Assignment(
                        ticket_id=ticket_id,
                        user_id=payload.assignee_id,
                        added_by=payload.actor_id,
                    )
                )
                db.add(
                    Notification(
                        user_id=payload.assignee_id,
                        ticket_id=ticket_id,
                        message=f"Assigned to Ticket #{ticket.id}: {ticket.subject}",
                    )
                )

    db.add(
        AuditEvent(
            ticket_id=ticket_id,
            actor=actor_name,
            event_type=(
                "ai_triage_accepted"
                if payload.accepted_as_suggested
                else "ai_triage_changed"
            ),
            payload={
                "category": payload.category,
                "priority": payload.priority,
                "assignee_id": payload.assignee_id,
            },
        )
    )
    db.commit()
    db.refresh(ticket)
    return get_ticket_detail(ticket_id, db)


@app.post("/tickets/{ticket_id}/ai/summary", response_model=AISummaryOut)
def generate_ai_summary(
    ticket_id: int, db: Session = Depends(get_db)
) -> AISummaryOut:
    """Generate an internal thread summary + open questions."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    result, run = run_summary(db, ticket)
    if result is None:
        return AISummaryOut(
            available=False, message="AI suggestion unavailable.", model=run.model
        )
    return AISummaryOut(
        available=True,
        summary=result.summary,
        open_questions=result.open_questions,
        model=run.model,
    )


@app.post("/tickets/{ticket_id}/ai/draft", response_model=AIDraftOut)
def generate_ai_draft(
    ticket_id: int, payload: AIDraftIn, db: Session = Depends(get_db)
) -> AIDraftOut:
    """Generate a reply draft in the requested tone (never sent automatically)."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    result, run = run_reply_draft(
        db, ticket, tone=payload.tone, summary_text=payload.summary
    )
    if result is None:
        return AIDraftOut(
            available=False,
            message="AI suggestion unavailable.",
            tone=payload.tone,
            model=run.model,
        )
    return AIDraftOut(
        available=True,
        tone=payload.tone,
        draft=result.draft,
        model=run.model,
    )


@app.post("/tickets/{ticket_id}/comments", response_model=TicketDetailOut)
def add_internal_comment(
    ticket_id: int, payload: CommentCreateIn, db: Session = Depends(get_db)
) -> TicketDetailOut:
    """Add an internal-only team comment; never sent to clients."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    author = db.get(User, payload.author_id)
    if author is None:
        raise HTTPException(status_code=404, detail="User not found")

    comment = Comment(
        ticket_id=ticket_id,
        author_id=payload.author_id,
        body=payload.body,
    )
    db.add(comment)
    db.flush()
    db.add(
        AuditEvent(
            ticket_id=ticket_id,
            actor=author.name,
            event_type="internal_comment_added",
            payload={"comment_id": comment.id, "author_id": author.id},
        )
    )
    db.commit()
    db.refresh(ticket)
    return get_ticket_detail(ticket_id, db)


@app.post("/tickets/{ticket_id}/reply", response_model=TicketDetailOut)
def send_client_reply(
    ticket_id: int, payload: ClientReplyIn, db: Session = Depends(get_db)
) -> TicketDetailOut:
    """Send a threaded reply to the client via SMTP and store it on the ticket."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    author = db.get(User, payload.author_id)
    if author is None:
        raise HTTPException(status_code=404, detail="User not found")

    ordered_msgs = sorted(ticket.messages, key=lambda m: m.sent_at)
    inbound_msgs = [m for m in ordered_msgs if m.direction == "in"]
    if not inbound_msgs:
        raise HTTPException(
            status_code=400,
            detail="Cannot reply: no incoming client email found on this ticket.",
        )

    to_email = inbound_msgs[-1].sender
    in_reply_to = ordered_msgs[-1].message_id
    references = " ".join(m.message_id for m in ordered_msgs[-10:])
    new_msg_id = f"<reply-{uuid4()}@supportdesk.local>"

    setting = db.scalar(select(MailboxSetting).limit(1))
    from_email = (setting.username if setting and setting.username else None) or author.email

    try:
        smtp_status = send_smtp_email(
            smtp_host=setting.smtp_host if setting else "",
            smtp_port=setting.smtp_port if setting else 587,
            username=setting.username if setting else "",
            password=setting.password if setting else "",
            from_email=from_email,
            to_email=to_email,
            subject=ticket.subject,
            body=payload.body,
            message_id=new_msg_id,
            in_reply_to=in_reply_to,
            references=references,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"SMTP send failed: {exc}",
        ) from exc

    db.add(
        Message(
            ticket_id=ticket_id,
            direction="out",
            sender=from_email,
            message_id=new_msg_id,
            in_reply_to=in_reply_to,
            references=references,
            body=payload.body,
            matched_by_subject=False,
            sent_at=utc_now(),
        )
    )
    db.add(
        AuditEvent(
            ticket_id=ticket_id,
            actor=author.name,
            event_type="client_reply_sent",
            payload={
                "to": to_email,
                "message_id": new_msg_id,
                "smtp_status": smtp_status,
            },
        )
    )

    if (
        payload.set_waiting_on_client
        and ticket.status != TicketStatus.WAITING_ON_CLIENT.value
    ):
        old_status = ticket.status
        ticket.status = TicketStatus.WAITING_ON_CLIENT.value
        db.add(
            AuditEvent(
                ticket_id=ticket_id,
                actor=author.name,
                event_type="status_changed",
                payload={
                    "old_status": old_status,
                    "new_status": ticket.status,
                    "reason": "client_reply_sent",
                },
            )
        )

    db.commit()
    db.refresh(ticket)
    return get_ticket_detail(ticket_id, db)


@app.get("/tickets/{ticket_id}/audit", response_model=list[AuditEventOut])
def get_ticket_audit(
    ticket_id: int,
    event_type: str | None = None,
    actor: str | None = None,
    db: Session = Depends(get_db),
) -> list[AuditEventOut]:
    """Return the append-only audit log for a ticket, filterable by type and actor."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    stmt = select(AuditEvent).where(AuditEvent.ticket_id == ticket_id)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    if actor:
        stmt = stmt.where(AuditEvent.actor.ilike(f"%{actor}%"))

    rows = db.scalars(stmt.order_by(AuditEvent.created_at.asc())).all()
    return [AuditEventOut.model_validate(r) for r in rows]


@app.post("/tickets/{ticket_id}/assign", response_model=TicketDetailOut)
def assign_member(
    ticket_id: int, payload: AssignIn, db: Session = Depends(get_db)
) -> TicketDetailOut:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    assignee = db.get(User, payload.user_id)
    if assignee is None:
        raise HTTPException(status_code=404, detail="User not found")
    actor = db.get(User, payload.added_by)

    existing = db.scalar(
        select(Assignment).where(
            Assignment.ticket_id == ticket_id, Assignment.user_id == payload.user_id
        )
    )
    if existing is None:
        db.add(
            Assignment(
                ticket_id=ticket_id,
                user_id=payload.user_id,
                added_by=payload.added_by,
            )
        )
        db.add(
            Notification(
                user_id=payload.user_id,
                ticket_id=ticket_id,
                message=f"Assigned to Ticket #{ticket.id}: {ticket.subject}",
            )
        )
        db.add(
            AuditEvent(
                ticket_id=ticket_id,
                actor=actor.name if actor else f"user:{payload.added_by}",
                event_type="assigned",
                payload={"assignee_id": assignee.id, "assignee_name": assignee.name},
            )
        )
        db.commit()
        db.refresh(ticket)

    return get_ticket_detail(ticket_id, db)


@app.patch("/tickets/{ticket_id}/status", response_model=TicketDetailOut)
def update_ticket_status(
    ticket_id: int, payload: StatusUpdateIn, db: Session = Depends(get_db)
) -> TicketDetailOut:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    old_status = ticket.status
    new_status = payload.status.value
    if old_status != new_status:
        ticket.status = new_status
        db.add(
            AuditEvent(
                ticket_id=ticket_id,
                actor=payload.actor,
                event_type="status_changed",
                payload={"old_status": old_status, "new_status": new_status},
            )
        )
        db.commit()
        db.refresh(ticket)

    return get_ticket_detail(ticket_id, db)


@app.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    user_id: int, db: Session = Depends(get_db)
) -> list[NotificationOut]:
    rows = db.scalars(
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.id.desc())
    ).all()
    return [NotificationOut.model_validate(n) for n in rows]


@app.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_notification_read(
    notification_id: int, db: Session = Depends(get_db)
) -> NotificationOut:
    notif = db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return NotificationOut.model_validate(notif)


@app.get("/settings/mailbox", response_model=MailboxSettingOut)
def get_mailbox_settings(db: Session = Depends(get_db)) -> MailboxSettingOut:
    s = db.scalar(select(MailboxSetting).limit(1))
    if s is None:
        s = MailboxSetting()
        db.add(s)
        db.commit()
        db.refresh(s)
    return MailboxSettingOut(
        imap_host=s.imap_host,
        imap_port=s.imap_port,
        username=s.username,
        has_password=bool(s.password),
        use_ssl=s.use_ssl,
        enabled=s.enabled,
        last_seen_uid=s.last_seen_uid,
        last_polled_at=s.last_polled_at,
        last_status=s.last_status,
        smtp_host=s.smtp_host,
        smtp_port=s.smtp_port,
    )


@app.put("/settings/mailbox", response_model=MailboxSettingOut)
def update_mailbox_settings(
    payload: MailboxSettingIn, db: Session = Depends(get_db)
) -> MailboxSettingOut:
    s = db.scalar(select(MailboxSetting).limit(1)) or MailboxSetting()
    s.imap_host = payload.imap_host
    s.imap_port = payload.imap_port
    s.username = payload.username
    if payload.password:
        s.password = payload.password
    s.use_ssl = payload.use_ssl
    s.enabled = payload.enabled
    s.smtp_host = payload.smtp_host
    s.smtp_port = payload.smtp_port
    db.add(s)
    db.commit()
    return get_mailbox_settings(db)


@app.post("/settings/mailbox/test")
def test_mailbox(db: Session = Depends(get_db)) -> dict[str, str | bool]:
    s = db.scalar(select(MailboxSetting).limit(1))
    if s is None:
        return {"ok": False, "message": "Mailbox not configured."}
    ok, msg = test_imap_connection(
        s.imap_host, s.imap_port, s.username, s.password, s.use_ssl
    )
    return {"ok": ok, "message": msg}


@app.post("/settings/mailbox/poll-now")
def poll_now(db: Session = Depends(get_db)) -> dict:
    return poll_mailbox_once(db, settings.storage_dir)
