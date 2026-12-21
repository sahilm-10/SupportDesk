import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type {
  AISummary,
  Client,
  MailboxSettings,
  NotificationItem,
  Ticket,
  TicketDetail,
  TicketStatus,
  User,
} from "./types";

const TRIAGE_CATEGORIES = [
  "Bug",
  "Billing",
  "Access",
  "Feature Request",
  "Question",
  "Other",
];
const TRIAGE_PRIORITIES = ["low", "medium", "high", "urgent"];

const STATUSES: TicketStatus[] = [
  "New",
  "In progress",
  "Waiting on client",
  "Resolved",
  "Closed",
];

function formatAge(iso: string): string {
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 60) return `${Math.max(0, mins)}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h`;
  return `${Math.floor(hrs / 24)}d`;
}

export default function App() {
  const [view, setView] = useState<"tickets" | "settings">("tickets");
  const [users, setUsers] = useState<User[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [currentUserId, setCurrentUserId] = useState<number>(1);
  const [error, setError] = useState<string | null>(null);

  // Ticket list state
  const [tab, setTab] = useState<"my" | "open" | "all">("all");
  const [filterClientId, setFilterClientId] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterAssigneeId, setFilterAssigneeId] = useState("");
  const [tickets, setTickets] = useState<Ticket[]>([]);

  // Detail state
  const [selectedTicket, setSelectedTicket] = useState<TicketDetail | null>(null);
  const [detailTab, setDetailTab] = useState<"timeline" | "audit">("timeline");
  const [assignUserId, setAssignUserId] = useState<string>("");
  const [commentText, setCommentText] = useState("");
  const [replyText, setReplyText] = useState("");
  const [setWaiting, setSetWaiting] = useState(true);
  const [auditTypeFilter, setAuditTypeFilter] = useState("");
  const [auditActorFilter, setAuditActorFilter] = useState("");

  // AI panel state (Day 6 & 7)
  const [editingTriage, setEditingTriage] = useState(false);
  const [triageCat, setTriageCat] = useState("Bug");
  const [triagePrio, setTriagePrio] = useState("medium");
  const [triageAssignee, setTriageAssignee] = useState<string>("");
  const [aiSummary, setAiSummary] = useState<AISummary | null>(null);
  const [draftTone, setDraftTone] = useState<"brief" | "moderate" | "detailed">("moderate");
  const [aiBusy, setAiBusy] = useState(false);

  // Notifications
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [showNotifs, setShowNotifs] = useState(false);

  // Simulate test email
  const [showSimEmail, setShowSimEmail] = useState(false);
  const [simSender, setSimSender] = useState("alice@acme.com");
  const [simSubject, setSimSubject] = useState("");
  const [simBody, setSimBody] = useState("");
  const [simReplyTo, setSimReplyTo] = useState("");

  // Settings
  const [mailbox, setMailbox] = useState<MailboxSettings | null>(null);
  const [imapPassword, setImapPassword] = useState("");
  const [mailboxMsg, setMailboxMsg] = useState<string | null>(null);

  const currentUser = users.find((u) => u.id === currentUserId);

  const loadTickets = useCallback(async () => {
    try {
      const data = await api.getTickets({
        tab,
        userId: currentUserId,
        clientId: filterClientId || undefined,
        status: filterStatus || undefined,
        assigneeId: filterAssigneeId || undefined,
      });
      setTickets(data);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [tab, currentUserId, filterClientId, filterStatus, filterAssigneeId]);

  const loadNotifications = useCallback(async () => {
    try {
      setNotifications(await api.getNotifications(currentUserId));
    } catch {
      // ignore initial load error
    }
  }, [currentUserId]);

  useEffect(() => {
    Promise.all([api.getUsers(), api.getClients()])
      .then(([u, c]) => {
        setUsers(u);
        setClients(c);
        if (u.length > 0) {
          setCurrentUserId(u[0].id);
          setAssignUserId(String(u[0].id));
        }
      })
      .catch((e) => setError((e as Error).message));
  }, []);

  useEffect(() => {
    loadTickets();
    loadNotifications();
  }, [loadTickets, loadNotifications]);

  useEffect(() => {
    if (view === "settings") {
      api.getMailboxSettings().then(setMailbox).catch((e) => setError((e as Error).message));
    }
  }, [view]);

  const openTicket = async (id: number) => {
    try {
      setError(null);
      const detail = await api.getTicketDetail(id);
      setSelectedTicket(detail);
      setAiSummary(null);
      setEditingTriage(false);
      if (detail.latest_triage?.available) {
        setTriageCat(detail.latest_triage.category || "Bug");
        setTriagePrio(detail.latest_triage.priority || "medium");
        setTriageAssignee(
          detail.latest_triage.suggested_assignee_id
            ? String(detail.latest_triage.suggested_assignee_id)
            : ""
        );
      }
      setView("tickets");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const handleAssign = async () => {
    if (!selectedTicket || !assignUserId) return;
    try {
      const updated = await api.assignTicket(
        selectedTicket.id,
        Number(assignUserId),
        currentUserId
      );
      setSelectedTicket(updated);
      loadTickets();
      loadNotifications();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const handleStatusChange = async (newStatus: TicketStatus) => {
    if (!selectedTicket) return;
    try {
      const updated = await api.updateStatus(
        selectedTicket.id,
        newStatus,
        currentUser?.name || "Agent"
      );
      setSelectedTicket(updated);
      loadTickets();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTicket || !commentText.trim()) return;
    try {
      setError(null);
      const updated = await api.addComment(
        selectedTicket.id,
        currentUserId,
        commentText.trim()
      );
      setSelectedTicket(updated);
      setCommentText("");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSendReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTicket || !replyText.trim()) return;
    try {
      setError(null);
      const updated = await api.sendReply(
        selectedTicket.id,
        currentUserId,
        replyText.trim(),
        setWaiting
      );
      setSelectedTicket(updated);
      setReplyText("");
      loadTickets();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSimEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setError(null);
      await api.sendTestEmail({
        sender: simSender,
        subject: simSubject,
        body: simBody,
        in_reply_to: simReplyTo || undefined,
      });
      setSimSubject("");
      setSimBody("");
      setSimReplyTo("");
      setShowSimEmail(false);
      loadTickets();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleNotificationClick = async (n: NotificationItem) => {
    if (!n.is_read) {
      await api.markNotificationRead(n.id);
      loadNotifications();
    }
    setShowNotifs(false);
    openTicket(n.ticket_id);
  };

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  return (
    <div>
      <header className="topbar">
        <div className="topbar-left">
          <span className="brand">Support Desk</span>
          <button
            className={`nav-btn ${view === "tickets" ? "active" : ""}`}
            onClick={() => {
              setView("tickets");
              setSelectedTicket(null);
            }}
          >
            Tickets
          </button>
          <button
            className={`nav-btn ${view === "settings" ? "active" : ""}`}
            onClick={() => setView("settings")}
          >
            Settings
          </button>
        </div>

        <div className="topbar-right">
          <label className="muted" style={{ color: "#cbd5e1" }}>
            Acting as:
          </label>
          <select
            value={currentUserId}
            onChange={(e) => {
              setCurrentUserId(Number(e.target.value));
              setSelectedTicket(null);
            }}
          >
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name} ({u.role})
              </option>
            ))}
          </select>

          <div className="notif-wrapper">
            <button className="nav-btn" onClick={() => setShowNotifs((v) => !v)}>
              Notifications {unreadCount > 0 ? `(${unreadCount})` : ""}
            </button>
            {showNotifs && (
              <div className="notif-dropdown">
                {notifications.length === 0 ? (
                  <div className="notif-item muted">No notifications yet.</div>
                ) : (
                  notifications.map((n) => (
                    <div
                      key={n.id}
                      className={`notif-item ${n.is_read ? "" : "unread"}`}
                      onClick={() => handleNotificationClick(n)}
                    >
                      <div>{n.message}</div>
                      <div className="muted">{formatAge(n.created_at)} ago</div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="container">
        {error && <div className="error-banner">{error}</div>}

        {view === "settings" && mailbox && (
          <div className="card">
            <h2>Mailbox Settings (IMAP)</h2>
            <p className="muted">
              Connect a test Gmail or Outlook mailbox using an App Password. Polling runs every 60s when enabled.
            </p>
            <div style={{ display: "grid", gap: 10, maxWidth: 460 }}>
              <input
                placeholder="IMAP Host (e.g. imap.gmail.com)"
                value={mailbox.imap_host}
                onChange={(e) => setMailbox({ ...mailbox, imap_host: e.target.value })}
              />
              <input
                type="number"
                placeholder="Port (993)"
                value={mailbox.imap_port}
                onChange={(e) =>
                  setMailbox({ ...mailbox, imap_port: Number(e.target.value) })
                }
              />
              <input
                placeholder="Username / Email"
                value={mailbox.username}
                onChange={(e) => setMailbox({ ...mailbox, username: e.target.value })}
              />
              <input
                type="password"
                placeholder={
                  mailbox.has_password ? "App Password (saved - leave blank to keep)" : "App Password"
                }
                value={imapPassword}
                onChange={(e) => setImapPassword(e.target.value)}
              />
              <input
                placeholder="SMTP Host (optional, e.g. smtp.gmail.com)"
                value={mailbox.smtp_host}
                onChange={(e) => setMailbox({ ...mailbox, smtp_host: e.target.value })}
              />
              <input
                type="number"
                placeholder="SMTP Port (587)"
                value={mailbox.smtp_port}
                onChange={(e) =>
                  setMailbox({ ...mailbox, smtp_port: Number(e.target.value) })
                }
              />
              <label className="row">
                <input
                  type="checkbox"
                  checked={mailbox.enabled}
                  onChange={(e) => setMailbox({ ...mailbox, enabled: e.target.checked })}
                />
                Enable automatic 60-second polling
              </label>

              <div className="row">
                <button
                  className="primary"
                  onClick={async () => {
                    const updated = await api.saveMailboxSettings({
                      imap_host: mailbox.imap_host,
                      imap_port: mailbox.imap_port,
                      username: mailbox.username,
                      password: imapPassword,
                      use_ssl: mailbox.use_ssl,
                      enabled: mailbox.enabled,
                      smtp_host: mailbox.smtp_host,
                      smtp_port: mailbox.smtp_port,
                    });
                    setMailbox(updated);
                    setImapPassword("");
                    setMailboxMsg("Settings saved.");
                  }}
                >
                  Save Settings
                </button>
                <button
                  className="secondary"
                  onClick={async () => {
                    const res = await api.testMailbox();
                    setMailboxMsg(res.message);
                  }}
                >
                  Test Connection
                </button>
                <button
                  className="secondary"
                  onClick={async () => {
                    const res = await api.pollNow();
                    setMailboxMsg(`Poll result: ${res.status}`);
                    loadTickets();
                  }}
                >
                  Poll Now
                </button>
              </div>
              {mailboxMsg && <div className="muted">{mailboxMsg}</div>}
              <div className="muted">
                Last status: <strong>{mailbox.last_status}</strong> | Last UID: {mailbox.last_seen_uid}
              </div>
            </div>
          </div>
        )}

        {view === "tickets" && !selectedTicket && (
          <>
            <div className="card">
              <div className="row space-between">
                <div className="tabs">
                  {(["my", "open", "all"] as const).map((t) => (
                    <button
                      key={t}
                      className={`tab-btn ${tab === t ? "active" : ""}`}
                      onClick={() => setTab(t)}
                    >
                      {t === "my" ? "My tickets" : t === "open" ? "Open" : "All"}
                    </button>
                  ))}
                </div>

                <div className="row">
                  <select
                    value={filterClientId}
                    onChange={(e) => setFilterClientId(e.target.value)}
                  >
                    <option value="">All clients</option>
                    {clients.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>

                  <select
                    value={filterStatus}
                    onChange={(e) => setFilterStatus(e.target.value)}
                  >
                    <option value="">All statuses</option>
                    {STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>

                  <select
                    value={filterAssigneeId}
                    onChange={(e) => setFilterAssigneeId(e.target.value)}
                  >
                    <option value="">All assignees</option>
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name}
                      </option>
                    ))}
                  </select>

                  <button
                    className="secondary"
                    onClick={() => setShowSimEmail((v) => !v)}
                  >
                    + Simulate Email
                  </button>
                </div>
              </div>

              {showSimEmail && (
                <form
                  onSubmit={handleSimEmail}
                  style={{ marginTop: 14, display: "grid", gap: 8 }}
                >
                  <div className="row">
                    <input
                      required
                      placeholder="Sender email"
                      value={simSender}
                      onChange={(e) => setSimSender(e.target.value)}
                    />
                    <input
                      required
                      style={{ flex: 1 }}
                      placeholder="Subject"
                      value={simSubject}
                      onChange={(e) => setSimSubject(e.target.value)}
                    />
                    <input
                      placeholder="In-Reply-To (optional)"
                      value={simReplyTo}
                      onChange={(e) => setSimReplyTo(e.target.value)}
                    />
                  </div>
                  <textarea
                    required
                    rows={2}
                    placeholder="Email body..."
                    value={simBody}
                    onChange={(e) => setSimBody(e.target.value)}
                  />
                  <div>
                    <button type="submit" className="primary">
                      Send Test Email
                    </button>
                  </div>
                </form>
              )}
            </div>

            <div className="card" style={{ padding: 0 }}>
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Client</th>
                    <th>Subject</th>
                    <th>Status</th>
                    <th>Assignees</th>
                    <th>Age</th>
                  </tr>
                </thead>
                <tbody>
                  {tickets.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="muted">
                        No tickets match the current view.
                      </td>
                    </tr>
                  ) : (
                    tickets.map((t) => (
                      <tr
                        key={t.id}
                        className="clickable"
                        onClick={() => openTicket(t.id)}
                      >
                        <td>#{t.id}</td>
                        <td>{t.client_name}</td>
                        <td>{t.subject}</td>
                        <td>
                          <span className={`badge status-${t.status}`}>
                            {t.status}
                          </span>
                        </td>
                        <td>
                          {t.assignees.length > 0
                            ? t.assignees.map((a) => a.name).join(", ")
                            : "—"}
                        </td>
                        <td>{formatAge(t.created_at)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}

        {view === "tickets" && selectedTicket && (
          <>
            <div className="card">
              <div className="row space-between">
                <div>
                  <button
                    className="secondary"
                    onClick={() => setSelectedTicket(null)}
                  >
                    ← Back to list
                  </button>
                  <h2 style={{ margin: "10px 0 4px" }}>
                    #{selectedTicket.id} — {selectedTicket.subject}
                  </h2>
                  <div className="muted">
                    Client: <strong>{selectedTicket.client_name}</strong>
                    {selectedTicket.category && (
                      <>
                        {" "}· Category: <span className="badge">{selectedTicket.category}</span>
                      </>
                    )}
                    {selectedTicket.priority && (
                      <>
                        {" "}· Priority: <span className="badge">{selectedTicket.priority}</span>
                      </>
                    )}
                  </div>
                </div>

                <div className="row">
                  <label className="muted">Status:</label>
                  <select
                    value={selectedTicket.status}
                    onChange={(e) =>
                      handleStatusChange(e.target.value as TicketStatus)
                    }
                  >
                    {STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <hr style={{ border: "none", borderTop: "1px solid #e2e8f0", margin: "14px 0" }} />

              <div className="row space-between">
                <div className="row">
                  <span className="muted">Assigned to:</span>
                  {selectedTicket.assignments.length === 0 ? (
                    <span className="muted">Unassigned</span>
                  ) : (
                    selectedTicket.assignments.map((a) => (
                      <span key={a.id} className="badge">
                        {a.user_name}
                      </span>
                    ))
                  )}
                </div>

                <div className="row">
                  <select
                    value={assignUserId}
                    onChange={(e) => setAssignUserId(e.target.value)}
                  >
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name}
                      </option>
                    ))}
                  </select>
                  <button className="primary" onClick={handleAssign}>
                    Assign Teammate
                  </button>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="row space-between" style={{ marginBottom: 10 }}>
                <strong>AI Assistant (AI suggests, people decide)</strong>
                <div className="row">
                  <button
                    className="secondary"
                    disabled={aiBusy}
                    onClick={async () => {
                      setAiBusy(true);
                      try {
                        await api.runTriage(selectedTicket.id);
                        await openTicket(selectedTicket.id);
                      } finally {
                        setAiBusy(false);
                      }
                    }}
                  >
                    Re-run Triage
                  </button>
                  <button
                    className="secondary"
                    disabled={aiBusy}
                    onClick={async () => {
                      setAiBusy(true);
                      try {
                        setAiSummary(await api.summarizeTicket(selectedTicket.id));
                      } finally {
                        setAiBusy(false);
                      }
                    }}
                  >
                    Summarize Thread
                  </button>
                  <select
                    value={draftTone}
                    onChange={(e) =>
                      setDraftTone(e.target.value as "brief" | "moderate" | "detailed")
                    }
                  >
                    <option value="brief">Tone: Brief</option>
                    <option value="moderate">Tone: Moderate</option>
                    <option value="detailed">Tone: Detailed</option>
                  </select>
                  <button
                    className="primary"
                    disabled={aiBusy}
                    onClick={async () => {
                      setAiBusy(true);
                      try {
                        const res = await api.draftReply(
                          selectedTicket.id,
                          draftTone,
                          aiSummary?.summary
                        );
                        if (res.available) {
                          setReplyText(res.draft);
                        } else {
                          setError(res.message || "AI suggestion unavailable.");
                        }
                      } finally {
                        setAiBusy(false);
                      }
                    }}
                  >
                    Draft Reply
                  </button>
                </div>
              </div>

              {selectedTicket.latest_triage && (
                <div
                  style={{
                    background: "#f8fafc",
                    border: "1px solid #e2e8f0",
                    borderRadius: 6,
                    padding: 12,
                    marginBottom: 10,
                  }}
                >
                  {!selectedTicket.latest_triage.available ? (
                    <span className="muted">
                      {selectedTicket.latest_triage.message || "AI suggestion unavailable."}
                    </span>
                  ) : !editingTriage ? (
                    <div className="row space-between">
                      <div>
                        <strong>Triage Suggestion:</strong>{" "}
                        <span className="badge">{selectedTicket.latest_triage.category}</span>{" "}
                        <span className="badge">{selectedTicket.latest_triage.priority}</span>{" "}
                        {selectedTicket.latest_triage.suggested_assignee_name && (
                          <span className="badge">
                            Assignee: {selectedTicket.latest_triage.suggested_assignee_name}
                          </span>
                        )}{" "}
                        <span className="muted">
                          (Confidence:{" "}
                          {Math.round((selectedTicket.latest_triage.confidence || 0) * 100)}%)
                        </span>
                      </div>
                      <div className="row">
                        <button
                          className="primary"
                          onClick={async () => {
                            const updated = await api.confirmTriage(selectedTicket.id, {
                              category: selectedTicket.latest_triage!.category || "Other",
                              priority: selectedTicket.latest_triage!.priority || "medium",
                              assignee_id:
                                selectedTicket.latest_triage!.suggested_assignee_id,
                              actor_id: currentUserId,
                              accepted_as_suggested: true,
                            });
                            setSelectedTicket(updated);
                            loadTickets();
                            loadNotifications();
                          }}
                        >
                          Accept
                        </button>
                        <button
                          className="secondary"
                          onClick={() => setEditingTriage(true)}
                        >
                          Change
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="row">
                      <select
                        value={triageCat}
                        onChange={(e) => setTriageCat(e.target.value)}
                      >
                        {TRIAGE_CATEGORIES.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                      <select
                        value={triagePrio}
                        onChange={(e) => setTriagePrio(e.target.value)}
                      >
                        {TRIAGE_PRIORITIES.map((p) => (
                          <option key={p} value={p}>
                            {p}
                          </option>
                        ))}
                      </select>
                      <select
                        value={triageAssignee}
                        onChange={(e) => setTriageAssignee(e.target.value)}
                      >
                        <option value="">No assignee change</option>
                        {users.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name}
                          </option>
                        ))}
                      </select>
                      <button
                        className="primary"
                        onClick={async () => {
                          const updated = await api.confirmTriage(selectedTicket.id, {
                            category: triageCat,
                            priority: triagePrio,
                            assignee_id: triageAssignee ? Number(triageAssignee) : null,
                            actor_id: currentUserId,
                            accepted_as_suggested: false,
                          });
                          setSelectedTicket(updated);
                          setEditingTriage(false);
                          loadTickets();
                          loadNotifications();
                        }}
                      >
                        Save Triage
                      </button>
                      <button
                        className="secondary"
                        onClick={() => setEditingTriage(false)}
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              )}

              {aiSummary && (
                <div
                  style={{
                    background: "#eff6ff",
                    border: "1px solid #bfdbfe",
                    borderRadius: 6,
                    padding: 12,
                  }}
                >
                  <div className="row space-between">
                    <strong>Thread Summary</strong>
                    <span className="badge warn">{aiSummary.label}</span>
                  </div>
                  {aiSummary.available ? (
                    <>
                      <p style={{ margin: "8px 0" }}>{aiSummary.summary}</p>
                      {aiSummary.open_questions.length > 0 && (
                        <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
                          {aiSummary.open_questions.map((q, idx) => (
                            <li key={idx} className="muted">
                              {q}
                            </li>
                          ))}
                        </ul>
                      )}
                    </>
                  ) : (
                    <p className="muted">{aiSummary.message}</p>
                  )}
                </div>
              )}
            </div>

            <div className="card">
              <div className="tabs" style={{ marginBottom: 14 }}>
                <button
                  className={`tab-btn ${detailTab === "timeline" ? "active" : ""}`}
                  onClick={() => setDetailTab("timeline")}
                >
                  Timeline ({selectedTicket.messages.length + selectedTicket.comments.length})
                </button>
                <button
                  className={`tab-btn ${detailTab === "audit" ? "active" : ""}`}
                  onClick={() => setDetailTab("audit")}
                >
                  Audit Trail ({selectedTicket.audit_events.length})
                </button>
              </div>

              {detailTab === "timeline" && (
                <>
                  {[
                    ...selectedTicket.messages.map((m) => ({
                      kind: "message" as const,
                      ts: new Date(m.sent_at).getTime(),
                      item: m,
                    })),
                    ...selectedTicket.comments.map((c) => ({
                      kind: "comment" as const,
                      ts: new Date(c.created_at).getTime(),
                      item: c,
                    })),
                  ]
                    .sort((a, b) => a.ts - b.ts)
                    .map((entry) =>
                      entry.kind === "message" ? (
                        <div
                          key={`m-${entry.item.id}`}
                          className={`message-card ${
                            entry.item.direction === "out" ? "outbound" : ""
                          }`}
                        >
                          <div className="row space-between">
                            <div>
                              <strong>{entry.item.sender}</strong>{" "}
                              <span className="badge">
                                {entry.item.direction === "out" ? "Sent to client" : "Inbound email"}
                              </span>{" "}
                              {entry.item.matched_by_subject && (
                                <span className="badge warn">Matched by subject</span>
                              )}
                            </div>
                            <span className="muted">
                              {new Date(entry.item.sent_at).toLocaleString()}
                            </span>
                          </div>
                          <p style={{ margin: "8px 0 4px", whiteSpace: "pre-wrap" }}>
                            {entry.item.body}
                          </p>
                          <div className="muted" style={{ fontSize: 11 }}>
                            Message-ID: {entry.item.message_id}
                          </div>
                          {entry.item.attachments.length > 0 && (
                            <div className="row" style={{ marginTop: 6 }}>
                              {entry.item.attachments.map((att) => (
                                <span key={att.id} className="badge">
                                  📎 {att.file_name} ({att.size} B)
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      ) : (
                        <div key={`c-${entry.item.id}`} className="comment-card">
                          <div className="row space-between">
                            <div>
                              <strong>{entry.item.author_name || `User #${entry.item.author_id}`}</strong>{" "}
                              <span className="badge">Internal</span>
                            </div>
                            <span className="muted">
                              {new Date(entry.item.created_at).toLocaleString()}
                            </span>
                          </div>
                          <p style={{ margin: "8px 0 0", whiteSpace: "pre-wrap" }}>
                            {entry.item.body}
                          </p>
                        </div>
                      )
                    )}

                  <hr style={{ border: "none", borderTop: "1px solid #e2e8f0", margin: "16px 0" }} />

                  <div style={{ display: "grid", gap: 16, gridTemplateColumns: "1fr 1fr" }}>
                    <form onSubmit={handleAddComment} style={{ display: "grid", gap: 8 }}>
                      <strong>Internal Comment (team only — never emailed)</strong>
                      <textarea
                        rows={3}
                        placeholder="Leave an internal note for teammates..."
                        value={commentText}
                        onChange={(e) => setCommentText(e.target.value)}
                      />
                      <div>
                        <button type="submit" className="secondary">
                          Add Internal Comment
                        </button>
                      </div>
                    </form>

                    <form onSubmit={handleSendReply} style={{ display: "grid", gap: 8 }}>
                      <strong>Reply to Client (via SMTP)</strong>
                      <textarea
                        rows={3}
                        placeholder="Write a reply to the client..."
                        value={replyText}
                        onChange={(e) => setReplyText(e.target.value)}
                      />
                      <div className="row space-between">
                        <label className="row muted">
                          <input
                            type="checkbox"
                            checked={setWaiting}
                            onChange={(e) => setSetWaiting(e.target.checked)}
                          />
                          Set status to Waiting on client
                        </label>
                        <button type="submit" className="primary">
                          Send Client Reply
                        </button>
                      </div>
                    </form>
                  </div>
                </>
              )}

              {detailTab === "audit" && (
                <>
                  <div className="row" style={{ marginBottom: 12 }}>
                    <input
                      placeholder="Filter by event type..."
                      value={auditTypeFilter}
                      onChange={(e) => setAuditTypeFilter(e.target.value)}
                    />
                    <input
                      placeholder="Filter by actor..."
                      value={auditActorFilter}
                      onChange={(e) => setAuditActorFilter(e.target.value)}
                    />
                  </div>
                  <table>
                    <thead>
                      <tr>
                        <th>Time</th>
                        <th>Actor</th>
                        <th>Event</th>
                        <th>Details</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedTicket.audit_events
                        .filter(
                          (ev) =>
                            (!auditTypeFilter ||
                              ev.event_type
                                .toLowerCase()
                                .includes(auditTypeFilter.toLowerCase())) &&
                            (!auditActorFilter ||
                              ev.actor
                                .toLowerCase()
                                .includes(auditActorFilter.toLowerCase()))
                        )
                        .map((ev) => (
                          <tr key={ev.id}>
                            <td className="muted">
                              {new Date(ev.created_at).toLocaleString()}
                            </td>
                            <td>{ev.actor}</td>
                            <td>
                              <span className="badge">{ev.event_type}</span>
                            </td>
                            <td className="muted">{JSON.stringify(ev.payload)}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
