from datetime import datetime

from pydantic import BaseModel, Field


class TestEmailIn(BaseModel):
    """Fake incoming email payload used on Day 1 to create a ticket."""

    sender: str = Field(..., examples=["alice@acme.com"])
    subject: str = Field(..., examples=["Cannot export monthly invoice PDF"])
    body: str = Field(..., examples=["When I click Export, the page returns a 500 error."])
    message_id: str | None = Field(
        default=None, examples=["<msg-001@acme.com>"]
    )
    in_reply_to: str | None = None
    references: str | None = None
    sent_at: datetime | None = None


class TicketOut(BaseModel):
    id: int
    client_id: int | None
    client_name: str
    subject: str
    status: str
    priority: str | None
    category: str | None
    message_id: str | None = None
    match_reason: str | None = None
    matched_by_subject: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
