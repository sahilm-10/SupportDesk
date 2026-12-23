import asyncio
from contextlib import asynccontextmanager, suppress
import mimetypes
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import (
    AIRun,
    Assignment,
    Attachment,
    AuditEvent,
    Client,
    Comment,
    MailboxSetting,
    Message,
    Notification,
    Project,
    ProjectMember,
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
    ClientCreateIn,
    ClientOut,
    ClientReplyIn,
    CommentCreateIn,
    CommentOut,
    LoginIn,
    MailboxSettingIn,
    MailboxSettingOut,
    NotificationOut,
    PriorityUpdateIn,
    ProjectAssignIn,
    ProjectCreateIn,
    ProjectOut,
    ProjectUpdateIn,
    StatusUpdateIn,
    TestEmailIn,
    TicketDetailOut,
    TicketOut,
    TokenOut,
    UserOut,
    UserCreateIn,
    UserUpdateIn,
)
from app.services.ai_service import run_reply_draft, run_summary, run_triage
from app.services.auth import create_access_token, decode_access_token, hash_password, verify_password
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
            conn.execute(
                text(
                    "ALTER TABLE users "
                    "ADD COLUMN IF NOT EXISTS can_reply BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
            conn.execute(
                text(
                    "UPDATE users SET role = 'admin', can_reply = TRUE WHERE role = 'agent'"
                )
            )
            conn.execute(
                text(
                    "UPDATE users SET can_reply = TRUE WHERE role = 'admin'"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE users "
                    "ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255) NOT NULL DEFAULT ''"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE tickets "
                    "ADD COLUMN IF NOT EXISTS project_id INTEGER REFERENCES projects(id)"
                )
            )
            conn.execute(
                text(
                    "UPDATE tickets t SET client_id = p.client_id "
                    "FROM projects p WHERE t.project_id = p.id AND t.client_id IS NULL"
                )
            )

    with SessionLocal() as db:
        default_pw_hash = hash_password("password123")
        if db.scalar(select(User.id).limit(1)) is None:
            db.add_all(
                [
                    User(name="Jordan (Admin)", email="jordan@supportdesk.local", password_hash=default_pw_hash, role="admin", can_reply=True),
                    User(name="Maya (Lead)", email="maya@supportdesk.local", password_hash=default_pw_hash, role="lead", can_reply=True),
                    User(name="Alex (Member)", email="alex@supportdesk.local", password_hash=default_pw_hash, role="member", can_reply=False),
                    User(name="Priya (Member)", email="priya@supportdesk.local", password_hash=default_pw_hash, role="member", can_reply=False),
                ]
            )
        else:
            for existing_user in db.scalars(select(User).where(User.password_hash == "")).all():
                existing_user.password_hash = default_pw_hash
            if db.scalar(select(User).where(User.email == "maya@supportdesk.local")) is None:
                db.add(
                    User(
                        name="Maya (Lead)",
                        email="maya@supportdesk.local",
                        password_hash=default_pw_hash,
                        role="lead",
                        can_reply=True,
                    )
                )
        if db.scalar(select(Client.id).limit(1)) is None:
            db.add_all(
                [
                    Client(name="Acme Corp", email_domain="acme.com"),
                    Client(name="Globex", email_domain="globex.com"),
                ]
            )
        db.flush()
        if db.scalar(select(Project.id).limit(1)) is None:
            acme = db.scalar(select(Client).where(Client.email_domain == "acme.com"))
            globex = db.scalar(select(Client).where(Client.email_domain == "globex.com"))
            lead = db.scalar(select(User).where(User.role == "lead"))
            members = db.scalars(select(User).where(User.role == "member").order_by(User.id)).all()
            if acme and lead:
                p1 = Project(client_id=acme.id, name="Billing Portal", lead_id=lead.id)
                p2 = Project(client_id=acme.id, name="Mobile App", lead_id=lead.id)
                db.add_all([p1, p2])
                db.flush()
                for m in members[:2]:
                    db.add(ProjectMember(project_id=p1.id, user_id=m.id))
                if members:
                    db.add(ProjectMember(project_id=p2.id, user_id=members[0].id))
            if globex and lead:
                p3 = Project(client_id=globex.id, name="Cloud API", lead_id=lead.id)
                db.add(p3)
                db.flush()
                if len(members) > 1:
                    db.add(ProjectMember(project_id=p3.id, user_id=members[1].id))
                elif members:
                    db.add(ProjectMember(project_id=p3.id, user_id=members[0].id))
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
_cors_list: list[str] = []
for _origin in settings.cors_origins.split(","):
    _o = _origin.strip().rstrip("/")
    if not _o:
        continue
    if _o.startswith("http://") or _o.startswith("https://"):
        _cors_list.append(_o)
    else:
        _cors_list.append(f"https://{_o}")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_list or ["*"],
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
        project_id=ticket.project_id,
        project_name=ticket.project.name if ticket.project else None,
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


def get_optional_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    """Resolve authenticated user from Bearer token if provided."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
        )
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )
    return user


@app.post("/auth/login", response_model=TokenOut)
def login(payload: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    """Authenticate a user with email and password stored in the database."""
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    token = create_access_token(user.id, user.role)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@app.get("/auth/me", response_model=UserOut)
def auth_me(current_user: User | None = Depends(get_optional_current_user)) -> UserOut:
    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
        )
    return UserOut.model_validate(current_user)


@app.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)) -> list[UserOut]:
    return [UserOut.model_validate(u) for u in db.scalars(select(User).order_by(User.id)).all()]


def _require_admin(db: Session, actor_id: int | None) -> User | None:
    if actor_id is None:
        return None
    actor = db.get(User, actor_id)
    if actor is None or actor.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required.",
        )
    return actor


@app.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateIn,
    actor_id: int | None = Query(default=None),
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    _require_admin(db, current_user.id if current_user else actor_id)
    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email already exists")
    user = User(
        name=payload.name,
        email=email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        can_reply=payload.can_reply if payload.role == "member" else True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@app.patch("/users/{target_user_id}", response_model=UserOut)
def update_user_role(
    target_user_id: int,
    payload: UserUpdateIn,
    actor_id: int | None = Query(default=None),
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    effective_actor_id = current_user.id if isinstance(current_user, User) else actor_id
    actor = db.get(User, effective_actor_id) if effective_actor_id is not None else None
    user = db.get(User, target_user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if actor is not None and actor.role == "lead":
        if payload.role is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admins can change user roles.",
            )
        if user.role != "member":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Project leads can only manage reply permissions for team members.",
            )
    else:
        _require_admin(db, effective_actor_id)

    if payload.role is not None:
        user.role = payload.role
        if payload.role in ("admin", "lead"):
            user.can_reply = True
    if payload.can_reply is not None:
        user.can_reply = payload.can_reply
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@app.get("/clients", response_model=list[ClientOut])
def list_clients(db: Session = Depends(get_db)) -> list[ClientOut]:
    return [ClientOut.model_validate(c) for c in db.scalars(select(Client).order_by(Client.id)).all()]


@app.post("/clients", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
def create_client(
    payload: ClientCreateIn,
    actor_id: int | None = Query(default=None),
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> ClientOut:
    _require_admin(db, current_user.id if current_user else actor_id)
    clean_name = payload.name.strip()
    domain = payload.email_domain.strip().lower()
    if db.scalar(
        select(Client).where(
            or_(
                func.lower(Client.name) == clean_name.lower(),
                Client.email_domain == domain,
            )
        )
    ):
        raise HTTPException(status_code=409, detail="Client already exists")
    client = Client(name=clean_name, email_domain=domain)
    db.add(client)
    db.commit()
    db.refresh(client)
    return ClientOut.model_validate(client)


def _to_project_out(db: Session, project: Project) -> ProjectOut:
    users_by_id = {u.id: u.name for u in db.scalars(select(User)).all()}
    member_ids = [m.user_id for m in project.members]
    return ProjectOut(
        id=project.id,
        client_id=project.client_id,
        client_name=project.client.name if project.client else "",
        name=project.name,
        lead_id=project.lead_id,
        lead_name=users_by_id.get(project.lead_id) if project.lead_id else None,
        member_ids=member_ids,
        member_names=[users_by_id.get(uid, f"User #{uid}") for uid in member_ids],
    )


@app.get("/projects", response_model=list[ProjectOut])
def list_projects(
    client_id: int | None = None, db: Session = Depends(get_db)
) -> list[ProjectOut]:
    stmt = select(Project).order_by(Project.id)
    if client_id is not None:
        stmt = stmt.where(Project.client_id == client_id)
    projects = db.scalars(stmt).all()
    return [_to_project_out(db, p) for p in projects]


@app.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateIn,
    actor_id: int | None = Query(default=None),
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    _require_admin(db, current_user.id if current_user else actor_id)
    if db.get(Client, payload.client_id) is None:
        raise HTTPException(status_code=404, detail="Client not found")
    clean_name = payload.name.strip()
    dup = db.scalar(
        select(Project).where(
            Project.client_id == payload.client_id,
            func.lower(Project.name) == clean_name.lower(),
        )
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Project already exists for this client.",
        )
    if payload.lead_id is not None:
        lead_user = db.get(User, payload.lead_id)
        if lead_user is None or lead_user.role != "lead":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Project lead must be a user with the Lead role.",
            )
    project = Project(
        client_id=payload.client_id,
        name=clean_name,
        lead_id=payload.lead_id,
    )
    db.add(project)
    db.flush()
    for uid in payload.member_ids:
        db.add(ProjectMember(project_id=project.id, user_id=uid))
    db.commit()
    db.refresh(project)
    return _to_project_out(db, project)


@app.put("/projects/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: int,
    payload: ProjectUpdateIn,
    actor_id: int | None = Query(default=None),
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    """Admin updates project name, lead, or team members."""
    _require_admin(db, current_user.id if isinstance(current_user, User) else actor_id)
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if payload.name is not None and payload.name.strip():
        clean_name = payload.name.strip()
        dup = db.scalar(
            select(Project).where(
                Project.client_id == project.client_id,
                func.lower(Project.name) == clean_name.lower(),
                Project.id != project_id,
            )
        )
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A project with this name already exists for this client.",
            )
        project.name = clean_name
    if payload.lead_id is not None:
        lead_user = db.get(User, payload.lead_id)
        if lead_user is None or lead_user.role != "lead":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Project lead must be a user with the Lead role.",
            )
        project.lead_id = payload.lead_id
    if payload.member_ids is not None:
        for old_pm in db.scalars(
            select(ProjectMember).where(ProjectMember.project_id == project_id)
        ).all():
            db.delete(old_pm)
        for uid in dict.fromkeys(payload.member_ids):
            db.add(ProjectMember(project_id=project_id, user_id=uid))
    db.commit()
    db.refresh(project)
    return _to_project_out(db, project)


@app.get("/attachments/{attachment_id}")
def get_attachment(
    attachment_id: int,
    download: bool = False,
    db: Session = Depends(get_db),
) -> FileResponse:
    """Open or download an email attachment in its original file format."""
    att = db.get(Attachment, attachment_id)
    if att is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    file_path = Path(att.storage_path)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Attachment file missing on disk")
    media_type, _ = mimetypes.guess_type(att.file_name)
    return FileResponse(
        path=file_path,
        media_type=media_type or "application/octet-stream",
        filename=att.file_name,
        content_disposition_type="attachment" if download else "inline",
    )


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
    current_user_auth: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> list[TicketOut]:
    effective_user_id = (
        current_user_auth.id
        if isinstance(current_user_auth, User)
        else user_id
    )
    stmt = select(Ticket)
    if tab == "open":
        stmt = stmt.where(
            Ticket.status.notin_([TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value])
        )
    elif tab == "my" and effective_user_id is not None:
        stmt = stmt.join(Assignment, Assignment.ticket_id == Ticket.id).where(
            Assignment.user_id == effective_user_id
        )

    if client_id is not None:
        stmt = stmt.where(Ticket.client_id == client_id)
    if ticket_status:
        stmt = stmt.where(Ticket.status == ticket_status)
    if assignee_id is not None:
        stmt = stmt.where(
            Ticket.id.in_(select(Assignment.ticket_id).where(Assignment.user_id == assignee_id))
        )

    # Role-based restriction: members see assigned tickets; leads see assigned or led-project tickets
    if effective_user_id is not None:
        current_user = db.get(User, effective_user_id)
        if current_user and current_user.role == "member":
            stmt = stmt.where(
                Ticket.id.in_(select(Assignment.ticket_id).where(Assignment.user_id == effective_user_id))
            )
        elif current_user and current_user.role == "lead":
            led_project_ids = select(Project.id).where(Project.lead_id == effective_user_id)
            assigned_ticket_ids = select(Assignment.ticket_id).where(Assignment.user_id == effective_user_id)
            stmt = stmt.where(
                or_(
                    Ticket.id.in_(assigned_ticket_ids),
                    Ticket.project_id.in_(led_project_ids),
                )
            )

    tickets = db.scalars(stmt.order_by(Ticket.id.desc())).all()
    return [_to_ticket_out(db, t) for t in tickets]


@app.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
def get_ticket_detail(
    ticket_id: int,
    db: Session = Depends(get_db),
    user_id: int | None = None,
    current_user_auth: User | None = Depends(get_optional_current_user),
) -> TicketDetailOut:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    effective_user_id = (
        current_user_auth.id
        if isinstance(current_user_auth, User)
        else user_id
    )
    if effective_user_id is not None:
        current_user = db.get(User, effective_user_id)
        if current_user and current_user.role == "member":
            assigned_ids = {a.user_id for a in ticket.assignments}
            if effective_user_id not in assigned_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Members can only view tickets assigned to them.",
                )
        elif current_user and current_user.role == "lead":
            assigned_ids = {a.user_id for a in ticket.assignments}
            led_ids = {
                p.id
                for p in db.scalars(select(Project).where(Project.lead_id == effective_user_id)).all()
            }
            if effective_user_id not in assigned_ids and ticket.project_id not in led_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Leads can only view tickets assigned to them or their projects.",
                )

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
    if actor is not None and actor.role == "member":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only agents or admins can confirm triage.",
        )
    actor_name = actor.name if actor else f"user:{payload.actor_id}"

    ticket.category = payload.category
    ticket.priority = payload.priority

    if payload.assignee_id is not None:
        assignee = db.get(User, payload.assignee_id)
        if assignee is not None and assignee.role == "member":
            existing_assignments = db.scalars(
                select(Assignment).where(Assignment.ticket_id == ticket_id)
            ).all()
            if not any(a.user_id == payload.assignee_id for a in existing_assignments):
                for old_a in existing_assignments:
                    db.delete(old_a)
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
        db,
        ticket,
        tone=payload.tone,
        summary_text=payload.summary,
        sender_name=payload.sender_name,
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
    if author.role == "member" and not author.can_reply:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This member does not have permission to reply to clients.",
        )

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
    user_id: int | None = None,
    db: Session = Depends(get_db),
) -> list[AuditEventOut]:
    """Return the append-only audit log for a ticket, filterable by type and actor."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    if user_id is not None:
        viewer = db.get(User, user_id)
        if viewer and viewer.role == "member":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Members cannot view audit logs.",
            )
        if viewer:
            db.add(
                AuditEvent(
                    ticket_id=ticket_id,
                    actor=viewer.name,
                    event_type="audit_viewed",
                    payload={"role": viewer.role},
                )
            )
            db.commit()

    stmt = select(AuditEvent).where(AuditEvent.ticket_id == ticket_id)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    if actor:
        stmt = stmt.where(AuditEvent.actor.ilike(f"%{actor}%"))

    rows = db.scalars(stmt.order_by(AuditEvent.created_at.asc())).all()
    return [AuditEventOut.model_validate(r) for r in rows]


@app.post("/tickets/{ticket_id}/assign-project", response_model=TicketDetailOut)
def assign_ticket_to_project(
    ticket_id: int,
    payload: ProjectAssignIn,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    """Admin assigns a ticket to a Project and routes it to that Project's Lead."""
    actor_id = current_user.id if isinstance(current_user, User) else payload.actor_id
    _require_admin(db, actor_id)

    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    project = db.get(Project, payload.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    ticket.project_id = project.id
    if project.client_id is not None:
        ticket.client_id = project.client_id
    if project.lead_id is not None:
        lead = db.get(User, project.lead_id)
        for old_a in db.scalars(select(Assignment).where(Assignment.ticket_id == ticket_id)).all():
            db.delete(old_a)
        db.add(
            Assignment(
                ticket_id=ticket_id,
                user_id=project.lead_id,
                added_by=actor_id,
            )
        )
        db.add(
            Notification(
                user_id=project.lead_id,
                ticket_id=ticket_id,
                message=f"Project '{project.name}' Ticket #{ticket.id} routed to you: {ticket.subject}",
            )
        )
        db.add(
            AuditEvent(
                ticket_id=ticket_id,
                actor=(db.get(User, actor_id).name if db.get(User, actor_id) else "Admin"),
                event_type="project_assigned",
                payload={
                    "project_name": project.name,
                    "lead_name": lead.name if lead else None,
                },
            )
        )

    db.commit()
    db.refresh(ticket)
    return get_ticket_detail(ticket_id, db)


@app.post("/tickets/{ticket_id}/assign", response_model=TicketDetailOut)
def assign_member(
    ticket_id: int,
    payload: AssignIn,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    assignee = db.get(User, payload.user_id)
    if assignee is None:
        raise HTTPException(status_code=404, detail="User not found")
    actor_id = current_user.id if isinstance(current_user, User) else payload.added_by
    actor = db.get(User, actor_id)
    if actor is not None and actor.role == "member":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins or project leads can assign tickets.",
        )
    if actor is not None and actor.role == "lead":
        if assignee.role != "member":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Project leads can only assign tickets to team members.",
            )
        if ticket.project_id is not None:
            proj_member_ids = {
                pm.user_id
                for pm in db.scalars(
                    select(ProjectMember).where(ProjectMember.project_id == ticket.project_id)
                ).all()
            }
            if assignee.id not in proj_member_ids:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Assignee is not a member of this ticket's project.",
                )
    elif assignee.role not in ("member", "lead"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only project leads or team members can be assigned to tickets.",
        )

    existing_assignments = db.scalars(
        select(Assignment).where(Assignment.ticket_id == ticket_id)
    ).all()
    already_same = any(a.user_id == payload.user_id for a in existing_assignments)
    if not already_same:
        previous_names = []
        for old_a in existing_assignments:
            old_u = db.get(User, old_a.user_id)
            if old_u:
                previous_names.append(old_u.name)
            db.delete(old_a)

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
                payload={
                    "assignee_id": assignee.id,
                    "assignee_name": assignee.name,
                    "previous_assignee": previous_names[0] if previous_names else None,
                },
            )
        )
        db.commit()
        db.refresh(ticket)

    return get_ticket_detail(ticket_id, db)


@app.patch("/tickets/{ticket_id}/status", response_model=TicketDetailOut)
def update_ticket_status(
    ticket_id: int, payload: StatusUpdateIn, db: Session = Depends(get_db)
) -> TicketDetailOut:
    if payload.actor_id is not None:
        actor = db.get(User, payload.actor_id)
        if actor is not None and actor.role == "member":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only agents or admins can change ticket status.",
            )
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


@app.patch("/tickets/{ticket_id}/priority", response_model=TicketDetailOut)
def update_ticket_priority(
    ticket_id: int,
    payload: PriorityUpdateIn,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    """Update ticket priority while the ticket is not Resolved or Closed."""
    actor_id = current_user.id if isinstance(current_user, User) else payload.actor_id
    actor = db.get(User, actor_id) if actor_id is not None else None
    if actor is not None and actor.role == "member":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins or project leads can change ticket priority.",
        )
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.status in (TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Priority cannot be changed once the ticket is resolved or closed.",
        )

    old_priority = ticket.priority
    if old_priority != payload.priority:
        ticket.priority = payload.priority
        db.add(
            AuditEvent(
                ticket_id=ticket_id,
                actor=actor.name if actor else payload.actor,
                event_type="priority_changed",
                payload={"old_priority": old_priority, "new_priority": payload.priority},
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
    payload: MailboxSettingIn,
    user_id: int | None = None,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> MailboxSettingOut:
    _require_admin(db, current_user.id if current_user else user_id)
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
def test_mailbox(
    user_id: int | None = None,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str | bool]:
    _require_admin(db, current_user.id if current_user else user_id)
    s = db.scalar(select(MailboxSetting).limit(1))
    if s is None:
        return {"ok": False, "message": "Mailbox not configured."}
    ok, msg = test_imap_connection(
        s.imap_host, s.imap_port, s.username, s.password, s.use_ssl
    )
    return {"ok": ok, "message": msg}


@app.post("/settings/mailbox/poll-now")
def poll_now(
    user_id: int | None = None,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(db, current_user.id if current_user else user_id)
    return poll_mailbox_once(db, settings.storage_dir)
