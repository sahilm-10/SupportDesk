from dataclasses import dataclass
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
import imaplib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MailboxSetting, utc_now
from app.services.threading import DuplicateMessageError, ingest_incoming_email


@dataclass
class ParsedEmail:
    sender: str
    subject: str
    body: str
    message_id: str | None
    in_reply_to: str | None
    references: str | None
    sent_at: datetime | None
    attachments: list[dict]


def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


def parse_raw_email(raw_bytes: bytes) -> ParsedEmail:
    """Parse RFC-822 email bytes into headers, plain-text body, and attachments."""
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    _, sender_email = parseaddr(msg.get("From", ""))
    sender = sender_email or msg.get("From", "").strip()
    subject = str(msg.get("Subject", "(no subject)")).strip()
    message_id = msg.get("Message-ID")
    in_reply_to = msg.get("In-Reply-To")
    references = msg.get("References")

    sent_at: datetime | None = None
    date_header = msg.get("Date")
    if date_header:
        try:
            parsed_dt = parsedate_to_datetime(date_header)
            if parsed_dt.tzinfo is None:
                parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
            sent_at = parsed_dt
        except (TypeError, ValueError):
            sent_at = None

    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[dict] = []

    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            disposition = (part.get_content_disposition() or "").lower()
            filename = part.get_filename()
            content_type = part.get_content_type()
            if disposition == "attachment" or filename:
                payload = part.get_payload(decode=True) or b""
                attachments.append(
                    {
                        "file_name": filename or "attachment.bin",
                        "content_bytes": payload,
                    }
                )
            elif content_type == "text/plain":
                plain_parts.append(part.get_content())
            elif content_type == "text/html":
                html_parts.append(part.get_content())
    else:
        content_type = msg.get_content_type()
        content = msg.get_content()
        if content_type == "text/html":
            html_parts.append(str(content))
        else:
            plain_parts.append(str(content))

    body = "\n".join(plain_parts).strip()
    if not body and html_parts:
        body = _strip_html("\n".join(html_parts))

    return ParsedEmail(
        sender=sender,
        subject=subject,
        body=body or "(empty body)",
        message_id=message_id.strip() if message_id else None,
        in_reply_to=in_reply_to.strip() if in_reply_to else None,
        references=references.strip() if references else None,
        sent_at=sent_at,
        attachments=attachments,
    )


def _open_imap(
    host: str, port: int, username: str, password: str, use_ssl: bool
) -> imaplib.IMAP4:
    client = (
        imaplib.IMAP4_SSL(host, port) if use_ssl else imaplib.IMAP4(host, port)
    )
    client.login(username, password)
    return client


def test_imap_connection(
    host: str, port: int, username: str, password: str, use_ssl: bool = True
) -> tuple[bool, str]:
    """Verify IMAP credentials and INBOX access."""
    if not host or not username or not password:
        return False, "Host, username, and password are required."
    try:
        client = _open_imap(host, port, username, password, use_ssl)
        status, data = client.select("INBOX", readonly=True)
        client.logout()
        if status != "OK":
            return False, f"Failed to select INBOX: {status}"
        count = data[0].decode() if data and data[0] else "0"
        return True, f"Connected to INBOX ({count} messages)."
    except Exception as exc:
        return False, f"Connection failed: {exc}"


def poll_mailbox_once(db: Session, storage_dir: str = "storage") -> dict:
    """Fetch new emails from IMAP (UID > last_seen_uid), ingest them, and update state."""
    setting = db.scalar(select(MailboxSetting).limit(1))
    if setting is None or not setting.imap_host or not setting.username or not setting.password:
        return {"processed": 0, "skipped_duplicates": 0, "status": "Not configured"}

    processed = 0
    skipped_duplicates = 0
    max_uid = setting.last_seen_uid

    try:
        client = _open_imap(
            setting.imap_host,
            setting.imap_port,
            setting.username,
            setting.password,
            setting.use_ssl,
        )
        client.select("INBOX")
        criteria = f"UID {setting.last_seen_uid + 1}:*" if setting.last_seen_uid > 0 else "UNSEEN"
        status, data = client.uid("search", None, criteria)
        if status == "OK" and data and data[0]:
            uids = [int(u) for u in data[0].split() if int(u) > setting.last_seen_uid]
            for uid in sorted(uids):
                fetch_status, msg_data = client.uid("fetch", str(uid), "(RFC822)")
                if fetch_status != "OK" or not msg_data:
                    continue
                raw_bytes = next(
                    (part[1] for part in msg_data if isinstance(part, tuple)),
                    None,
                )
                if not raw_bytes:
                    continue
                parsed = parse_raw_email(raw_bytes)
                try:
                    ingest_incoming_email(
                        db,
                        sender=parsed.sender,
                        subject=parsed.subject,
                        body=parsed.body,
                        message_id=parsed.message_id,
                        in_reply_to=parsed.in_reply_to,
                        references=parsed.references,
                        sent_at=parsed.sent_at,
                        attachments=parsed.attachments,
                        storage_dir=storage_dir,
                    )
                    processed += 1
                except DuplicateMessageError:
                    db.rollback()
                    skipped_duplicates += 1
                max_uid = max(max_uid, uid)

        client.logout()
        setting.last_seen_uid = max_uid
        setting.last_polled_at = utc_now()
        setting.last_status = f"OK ({processed} new, {skipped_duplicates} duplicate)"
        db.commit()
        return {
            "processed": processed,
            "skipped_duplicates": skipped_duplicates,
            "status": setting.last_status,
        }
    except Exception as exc:
        db.rollback()
        setting = db.scalar(select(MailboxSetting).limit(1))
        if setting is not None:
            setting.last_polled_at = utc_now()
            setting.last_status = f"Error: {exc}"
            db.commit()
        return {
            "processed": processed,
            "skipped_duplicates": skipped_duplicates,
            "status": f"Error: {exc}",
        }
