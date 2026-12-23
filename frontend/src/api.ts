import type {
  AIDraft,
  AISummary,
  AITriageSuggestion,
  AuditEvent,
  Client,
  MailboxSettings,
  NotificationItem,
  Project,
  Ticket,
  TicketDetail,
  TicketStatus,
  User,
} from "./types";

const RAW_API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").trim().replace(/\/+$/, "");
const API_BASE =
  RAW_API_URL.startsWith("http://") || RAW_API_URL.startsWith("https://")
    ? RAW_API_URL
    : `https://${RAW_API_URL}`;
const TOKEN_KEY = "supportdesk_token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json() as Promise<T>;
}

export function getAttachmentUrl(attachmentId: number, download = false): string {
  return `${API_BASE}/attachments/${attachmentId}${download ? "?download=true" : ""}`;
}

export const api = {
  login: (email: string, password: string) =>
    request<{ access_token: string; token_type: string; user: User }>(
      "/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      }
    ),
  me: () => request<User>("/auth/me"),
  getUsers: () => request<User[]>("/users"),
  createUser: (
    actorId: number,
    payload: {
      name: string;
      email: string;
      password: string;
      role: "member" | "lead" | "admin";
      can_reply: boolean;
    }
  ) =>
    request<User>(`/users?actor_id=${actorId}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateUser: (
    actorId: number,
    targetUserId: number,
    payload: { role?: "member" | "lead" | "admin"; can_reply?: boolean }
  ) =>
    request<User>(`/users/${targetUserId}?actor_id=${actorId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  getClients: () => request<Client[]>("/clients"),
  createClient: (actorId: number, payload: { name: string; email_domain: string }) =>
    request<Client>(`/clients?actor_id=${actorId}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getProjects: (clientId?: number) =>
    request<Project[]>(clientId ? `/projects?client_id=${clientId}` : "/projects"),
  createProject: (
    actorId: number,
    payload: { client_id: number; name: string; lead_id: number | null; member_ids: number[] }
  ) =>
    request<Project>(`/projects?actor_id=${actorId}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateProject: (
    actorId: number,
    projectId: number,
    payload: { name?: string; lead_id?: number | null; member_ids?: number[] }
  ) =>
    request<Project>(`/projects/${projectId}?actor_id=${actorId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  assignProject: (ticketId: number, projectId: number, actorId: number) =>
    request<TicketDetail>(`/tickets/${ticketId}/assign-project`, {
      method: "POST",
      body: JSON.stringify({ project_id: projectId, actor_id: actorId }),
    }),
  getTickets: (params: {
    tab: "my" | "open" | "all";
    userId?: number;
    clientId?: string;
    status?: string;
    assigneeId?: string;
  }) => {
    const qs = new URLSearchParams({ tab: params.tab });
    if (params.userId) qs.set("user_id", String(params.userId));
    if (params.clientId) qs.set("client_id", params.clientId);
    if (params.status) qs.set("status", params.status);
    if (params.assigneeId) qs.set("assignee_id", params.assigneeId);
    return request<Ticket[]>(`/tickets?${qs.toString()}`);
  },
  getTicketDetail: (id: number, userId?: number) =>
    request<TicketDetail>(
      userId ? `/tickets/${id}?user_id=${userId}` : `/tickets/${id}`
    ),
  getTicketAudit: (id: number, userId: number) =>
    request<AuditEvent[]>(`/tickets/${id}/audit?user_id=${userId}`),
  assignTicket: (ticketId: number, userId: number, addedBy: number) =>
    request<TicketDetail>(`/tickets/${ticketId}/assign`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId, added_by: addedBy }),
    }),
  updateStatus: (
    ticketId: number,
    status: TicketStatus,
    actor: string,
    actorId: number
  ) =>
    request<TicketDetail>(`/tickets/${ticketId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, actor, actor_id: actorId }),
    }),
  updatePriority: (
    ticketId: number,
    priority: "low" | "medium" | "high" | "urgent",
    actor: string,
    actorId: number
  ) =>
    request<TicketDetail>(`/tickets/${ticketId}/priority`, {
      method: "PATCH",
      body: JSON.stringify({ priority, actor, actor_id: actorId }),
    }),
  addComment: (ticketId: number, authorId: number, body: string) =>
    request<TicketDetail>(`/tickets/${ticketId}/comments`, {
      method: "POST",
      body: JSON.stringify({ author_id: authorId, body }),
    }),
  sendReply: (
    ticketId: number,
    authorId: number,
    body: string,
    setWaitingOnClient: boolean
  ) =>
    request<TicketDetail>(`/tickets/${ticketId}/reply`, {
      method: "POST",
      body: JSON.stringify({
        author_id: authorId,
        body,
        set_waiting_on_client: setWaitingOnClient,
      }),
    }),
  sendTestEmail: (payload: {
    sender: string;
    subject: string;
    body: string;
    in_reply_to?: string;
  }) =>
    request<Ticket>("/tickets/test-email", {
      method: "POST",
      body: JSON.stringify({
        sender: payload.sender,
        subject: payload.subject,
        body: payload.body,
        in_reply_to: payload.in_reply_to || null,
      }),
    }),
  getNotifications: (userId: number) =>
    request<NotificationItem[]>(`/notifications?user_id=${userId}`),
  markNotificationRead: (id: number) =>
    request<NotificationItem>(`/notifications/${id}/read`, { method: "POST" }),
  getMailboxSettings: () => request<MailboxSettings>("/settings/mailbox"),
  saveMailboxSettings: (
    userId: number,
    payload: {
      imap_host: string;
      imap_port: number;
      username: string;
      password: string;
      use_ssl: boolean;
      enabled: boolean;
      smtp_host: string;
      smtp_port: number;
    }
  ) =>
    request<MailboxSettings>(`/settings/mailbox?user_id=${userId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testMailbox: (userId: number) =>
    request<{ ok: boolean; message: string }>(
      `/settings/mailbox/test?user_id=${userId}`,
      { method: "POST" }
    ),
  pollNow: (userId: number) =>
    request<{ processed: number; skipped_duplicates: number; status: string }>(
      `/settings/mailbox/poll-now?user_id=${userId}`,
      { method: "POST" }
    ),
  runTriage: (ticketId: number) =>
    request<AITriageSuggestion>(`/tickets/${ticketId}/ai/triage`, {
      method: "POST",
    }),
  confirmTriage: (
    ticketId: number,
    payload: {
      category: string;
      priority: string;
      assignee_id: number | null;
      actor_id: number;
      accepted_as_suggested: boolean;
    }
  ) =>
    request<TicketDetail>(`/tickets/${ticketId}/ai/triage/confirm`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  summarizeTicket: (ticketId: number) =>
    request<AISummary>(`/tickets/${ticketId}/ai/summary`, { method: "POST" }),
  draftReply: (
    ticketId: number,
    tone: "brief" | "moderate" | "detailed",
    summary?: string,
    senderName?: string
  ) =>
    request<AIDraft>(`/tickets/${ticketId}/ai/draft`, {
      method: "POST",
      body: JSON.stringify({
        tone,
        summary: summary || null,
        sender_name: senderName || "Support Team",
      }),
    }),
};
