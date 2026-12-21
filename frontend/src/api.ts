import type {
  AIDraft,
  AISummary,
  AITriageSuggestion,
  Client,
  MailboxSettings,
  NotificationItem,
  Ticket,
  TicketDetail,
  TicketStatus,
  User,
} from "./types";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getUsers: () => request<User[]>("/users"),
  getClients: () => request<Client[]>("/clients"),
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
  getTicketDetail: (id: number) => request<TicketDetail>(`/tickets/${id}`),
  assignTicket: (ticketId: number, userId: number, addedBy: number) =>
    request<TicketDetail>(`/tickets/${ticketId}/assign`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId, added_by: addedBy }),
    }),
  updateStatus: (ticketId: number, status: TicketStatus, actor: string) =>
    request<TicketDetail>(`/tickets/${ticketId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, actor }),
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
  saveMailboxSettings: (payload: {
    imap_host: string;
    imap_port: number;
    username: string;
    password: string;
    use_ssl: boolean;
    enabled: boolean;
    smtp_host: string;
    smtp_port: number;
  }) =>
    request<MailboxSettings>("/settings/mailbox", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testMailbox: () =>
    request<{ ok: boolean; message: string }>("/settings/mailbox/test", {
      method: "POST",
    }),
  pollNow: () =>
    request<{ processed: number; skipped_duplicates: number; status: string }>(
      "/settings/mailbox/poll-now",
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
    summary?: string
  ) =>
    request<AIDraft>(`/tickets/${ticketId}/ai/draft`, {
      method: "POST",
      body: JSON.stringify({ tone, summary: summary || null }),
    }),
};
