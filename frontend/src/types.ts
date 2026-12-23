export type TicketStatus =
  | "New"
  | "In progress"
  | "Waiting on client"
  | "Resolved"
  | "Closed";

export interface User {
  id: number;
  name: string;
  email: string;
  role: "member" | "lead" | "admin";
  can_reply: boolean;
}

export interface Project {
  id: number;
  client_id: number;
  client_name: string;
  name: string;
  lead_id: number | null;
  lead_name: string | null;
  member_ids: number[];
  member_names: string[];
}

export interface Client {
  id: number;
  name: string;
  email_domain: string;
}

export interface Attachment {
  id: number;
  file_name: string;
  size: number;
  storage_path: string;
}

export interface Message {
  id: number;
  direction: string;
  sender: string;
  message_id: string;
  in_reply_to: string | null;
  body: string;
  matched_by_subject: boolean;
  sent_at: string;
  attachments: Attachment[];
}

export interface Assignment {
  id: number;
  user_id: number;
  user_name: string;
  added_by: number;
  added_at: string;
}

export interface AuditEvent {
  id: number;
  ticket_id: number;
  actor: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface Ticket {
  id: number;
  client_id: number | null;
  client_name: string;
  project_id: number | null;
  project_name: string | null;
  subject: string;
  status: TicketStatus;
  priority: string | null;
  category: string | null;
  assignees: User[];
  created_at: string;
  updated_at: string;
}

export interface CommentItem {
  id: number;
  author_id: number;
  author_name: string;
  body: string;
  created_at: string;
}

export interface AITriageSuggestion {
  available: boolean;
  message: string;
  category: string | null;
  priority: string | null;
  suggested_assignee_id: number | null;
  suggested_assignee_name: string | null;
  confidence: number | null;
  model: string;
}

export interface AISummary {
  available: boolean;
  message: string;
  label: string;
  summary: string;
  open_questions: string[];
  model: string;
}

export interface AIDraft {
  available: boolean;
  message: string;
  tone: string;
  draft: string;
  model: string;
}

export interface TicketDetail extends Ticket {
  messages: Message[];
  comments: CommentItem[];
  assignments: Assignment[];
  audit_events: AuditEvent[];
  latest_triage: AITriageSuggestion | null;
}

export interface NotificationItem {
  id: number;
  user_id: number;
  ticket_id: number;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface MailboxSettings {
  imap_host: string;
  imap_port: number;
  username: string;
  has_password: boolean;
  use_ssl: boolean;
  enabled: boolean;
  last_seen_uid: number;
  last_polled_at: string | null;
  last_status: string;
  smtp_host: string;
  smtp_port: number;
}
