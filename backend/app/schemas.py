from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models import TicketStatus


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    can_reply: bool = False

    model_config = {"from_attributes": True}


class UserCreateIn(BaseModel):
    name: str = Field(..., min_length=1)
    email: str = Field(..., min_length=3)
    password: str = Field(default="password123", min_length=4)
    role: Literal["member", "lead", "admin"] = "member"
    can_reply: bool = False


class LoginIn(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class UserUpdateIn(BaseModel):
    role: Literal["member", "lead", "admin"] | None = None
    can_reply: bool | None = None


class ClientOut(BaseModel):
    id: int
    name: str
    email_domain: str

    model_config = {"from_attributes": True}


class ClientCreateIn(BaseModel):
    name: str = Field(..., min_length=1)
    email_domain: str = Field(..., min_length=3)


class ProjectOut(BaseModel):
    id: int
    client_id: int
    client_name: str
    name: str
    lead_id: int | None
    lead_name: str | None = None
    member_ids: list[int] = []
    member_names: list[str] = []


class ProjectCreateIn(BaseModel):
    client_id: int
    name: str = Field(..., min_length=1)
    lead_id: int | None = None
    member_ids: list[int] = []


class ProjectUpdateIn(BaseModel):
    name: str | None = None
    lead_id: int | None = None
    member_ids: list[int] | None = None


class ProjectAssignIn(BaseModel):
    project_id: int
    actor_id: int


class TestEmailIn(BaseModel):
    """Fake incoming email payload to create or thread a ticket."""

    sender: str = Field(..., examples=["alice@acme.com"])
    subject: str = Field(..., examples=["Cannot export monthly invoice PDF"])
    body: str = Field(..., examples=["When I click Export, the page returns a 500 error."])
    message_id: str | None = Field(default=None, examples=["<msg-001@acme.com>"])
    in_reply_to: str | None = None
    references: str | None = None
    sent_at: datetime | None = None


class AttachmentOut(BaseModel):
    id: int
    file_name: str
    size: int
    storage_path: str

    model_config = {"from_attributes": True}


class MessageOut(BaseModel):
    id: int
    direction: str
    sender: str
    message_id: str
    in_reply_to: str | None
    body: str
    matched_by_subject: bool
    sent_at: datetime
    attachments: list[AttachmentOut] = []

    model_config = {"from_attributes": True}


class CommentOut(BaseModel):
    id: int
    author_id: int
    author_name: str = ""
    body: str
    created_at: datetime

    model_config = {"from_attributes": True}


class CommentCreateIn(BaseModel):
    author_id: int
    body: str = Field(..., min_length=1)


class ClientReplyIn(BaseModel):
    author_id: int
    body: str = Field(..., min_length=1)
    set_waiting_on_client: bool = True


class AssignmentOut(BaseModel):
    id: int
    user_id: int
    user_name: str
    added_by: int
    added_at: datetime


class AuditEventOut(BaseModel):
    id: int
    ticket_id: int
    actor: str
    event_type: str
    payload: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class TicketOut(BaseModel):
    id: int
    client_id: int | None
    client_name: str
    project_id: int | None = None
    project_name: str | None = None
    subject: str
    status: str
    priority: str | None
    category: str | None
    assignees: list[UserOut] = []
    message_id: str | None = None
    match_reason: str | None = None
    matched_by_subject: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AITriageSuggestionOut(BaseModel):
    available: bool = True
    message: str = ""
    category: str | None = None
    priority: str | None = None
    suggested_assignee_id: int | None = None
    suggested_assignee_name: str | None = None
    confidence: float | None = None
    model: str = ""


class AITriageConfirmIn(BaseModel):
    category: str = Field(..., min_length=1)
    priority: Literal["low", "medium", "high", "urgent"]
    assignee_id: int | None = None
    actor_id: int
    accepted_as_suggested: bool = True


class AISummaryOut(BaseModel):
    available: bool = True
    message: str = ""
    label: str = "AI summary; verify before acting."
    summary: str = ""
    open_questions: list[str] = []
    model: str = ""


class AIDraftIn(BaseModel):
    tone: Literal["brief", "moderate", "detailed"] = "moderate"
    summary: str | None = None
    sender_name: str = "Support Team"


class AIDraftOut(BaseModel):
    available: bool = True
    message: str = ""
    tone: str = "moderate"
    draft: str = ""
    model: str = ""


class TicketDetailOut(TicketOut):
    messages: list[MessageOut] = []
    comments: list[CommentOut] = []
    assignments: list[AssignmentOut] = []
    audit_events: list[AuditEventOut] = []
    latest_triage: AITriageSuggestionOut | None = None


class AssignIn(BaseModel):
    user_id: int
    added_by: int


class StatusUpdateIn(BaseModel):
    status: TicketStatus
    actor: str = "admin"
    actor_id: int | None = None


class PriorityUpdateIn(BaseModel):
    priority: Literal["low", "medium", "high", "urgent"]
    actor: str = "admin"
    actor_id: int | None = None


class NotificationOut(BaseModel):
    id: int
    user_id: int
    ticket_id: int
    message: str
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class MailboxSettingIn(BaseModel):
    imap_host: str = ""
    imap_port: int = 993
    username: str = ""
    password: str = ""
    use_ssl: bool = True
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587


class MailboxSettingOut(BaseModel):
    imap_host: str
    imap_port: int
    username: str
    has_password: bool
    use_ssl: bool
    enabled: bool
    last_seen_uid: int
    last_polled_at: datetime | None
    last_status: str
    smtp_host: str
    smtp_port: int
