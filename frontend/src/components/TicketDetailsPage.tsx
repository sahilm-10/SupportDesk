import { useEffect, useState } from "react";
import { api, getAttachmentUrl } from "../api";
import type {
  AISummary,
  Project,
  TicketDetail,
  TicketStatus,
  User,
} from "../types";
import {
  displayName,
  formatAuditDetails,
  formatRelativeTime,
  getInitials,
  priorityBadgeClass,
  statusBadgeClass,
} from "../utils";

const STATUSES: TicketStatus[] = [
  "New",
  "In progress",
  "Waiting on client",
  "Resolved",
  "Closed",
];
const TRIAGE_CATEGORIES = [
  "Bug",
  "Billing",
  "Access",
  "Feature Request",
  "Question",
  "Other",
];
const TRIAGE_PRIORITIES = ["low", "medium", "high", "urgent"];

interface TicketDetailsPageProps {
  ticket: TicketDetail;
  currentUser: User;
  users: User[];
  onUsersChange: (fn: (prev: User[]) => User[]) => void;
  projects: Project[];
  onBack: () => void;
  onTicketUpdated: (updated: TicketDetail) => void;
  onNotify: (msg: string, kind?: "success" | "error" | "info") => void;
}

export function TicketDetailsPage({
  ticket,
  currentUser,
  users,
  onUsersChange,
  projects,
  onBack,
  onTicketUpdated,
  onNotify,
}: TicketDetailsPageProps) {
  const isAdmin = currentUser.role === "admin";
  const isLead = currentUser.role === "lead";
  const canManageTickets = isAdmin || isLead;
  const canReplyToClient = isAdmin || isLead || Boolean(currentUser.can_reply);

  const [detailTab, setDetailTab] = useState<"timeline" | "audit">("timeline");
  const [auditTypeFilter, setAuditTypeFilter] = useState("");
  const [auditActorFilter, setAuditActorFilter] = useState("");

  // Properties state
  const teamMembers = users.filter((u) => u.role === "member");
  const projectLeads = users.filter((u) => u.role === "lead");
  const selectedProject = ticket.project_id
    ? projects.find((p) => p.id === ticket.project_id) || null
    : null;
  const scopedMembers =
    selectedProject && selectedProject.member_ids.length > 0
      ? teamMembers.filter((m) => selectedProject.member_ids.includes(m.id))
      : teamMembers;
  const currentAssigneeId = ticket.assignments[0]?.user_id ?? null;
  const availableMembers = scopedMembers.filter((m) => m.id !== currentAssigneeId);
  const availableLeads = projectLeads.filter((l) => l.id !== currentAssigneeId);
  const isPriorityLocked = ticket.status === "Resolved" || ticket.status === "Closed";

  const [assignProjectId, setAssignProjectId] = useState<string>("");
  const [assignLeadId, setAssignLeadId] = useState<string>("");
  const [assignUserId, setAssignUserId] = useState<string>("");
  const [showMoreMenu, setShowMoreMenu] = useState(false);

  useEffect(() => {
    if (!showMoreMenu) return;
    const handleOutside = (e: MouseEvent) => {
      if (!(e.target as HTMLElement).closest(".popover-wrap")) {
        setShowMoreMenu(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setShowMoreMenu(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEsc);
    };
  }, [showMoreMenu]);

  // Triage & summary state
  const [editingTriage, setEditingTriage] = useState(false);
  const [triageCat, setTriageCat] = useState("Bug");
  const [triagePrio, setTriagePrio] = useState("medium");
  const [triageAssignee, setTriageAssignee] = useState<string>("");
  const [aiSummary, setAiSummary] = useState<AISummary | null>(null);
  const [aiBusy, setAiBusy] = useState(false);

  // Unified Composer state (Section 6.4)
  const [composerMode, setComposerMode] = useState<"reply" | "note">(
    canReplyToClient ? "reply" : "note"
  );
  const [replyText, setReplyText] = useState("");
  const [noteText, setNoteText] = useState("");
  const [draftTone, setDraftTone] = useState<"brief" | "moderate" | "detailed">("moderate");
  const [setWaiting, setSetWaiting] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setDetailTab("timeline");
    setAiSummary(null);
    setEditingTriage(false);
    setReplyText("");
    setNoteText("");
    setComposerMode(canReplyToClient ? "reply" : "note");
    if (ticket.latest_triage?.available) {
      setTriageCat(ticket.latest_triage.category || "Bug");
      setTriagePrio(ticket.latest_triage.priority || "medium");
      setTriageAssignee(
        ticket.latest_triage.suggested_assignee_id
          ? String(ticket.latest_triage.suggested_assignee_id)
          : ""
      );
    }
    const matchingProjs = projects.filter(
      (p) => !ticket.client_id || p.client_id === ticket.client_id
    );
    if (ticket.project_id) {
      setAssignProjectId(String(ticket.project_id));
    } else if (matchingProjs.length > 0) {
      setAssignProjectId(String(matchingProjs[0].id));
    }
  }, [ticket.id, canReplyToClient, projects, ticket.client_id, ticket.project_id, ticket.latest_triage]);

  useEffect(() => {
    if (availableMembers.length > 0) {
      if (!availableMembers.some((m) => String(m.id) === assignUserId)) {
        setAssignUserId(String(availableMembers[0].id));
      }
    } else {
      setAssignUserId("");
    }
    if (availableLeads.length > 0) {
      if (!availableLeads.some((l) => String(l.id) === assignLeadId)) {
        setAssignLeadId(String(availableLeads[0].id));
      }
    } else {
      setAssignLeadId("");
    }
  }, [ticket.id, currentAssigneeId, ticket.project_id, users, projects]);

  const handleStatusChange = async (newStatus: TicketStatus) => {
    try {
      const updated = await api.updateStatus(
        ticket.id,
        newStatus,
        currentUser.name,
        currentUser.id
      );
      onTicketUpdated(updated);
      onNotify(`Status updated to ${newStatus}`, "success");
    } catch (e) {
      onNotify((e as Error).message, "error");
    }
  };

  const handlePriorityChange = async (
    newPriority: "low" | "medium" | "high" | "urgent"
  ) => {
    try {
      const updated = await api.updatePriority(
        ticket.id,
        newPriority,
        currentUser.name,
        currentUser.id
      );
      onTicketUpdated(updated);
      onNotify(`Priority updated to ${newPriority}`, "success");
    } catch (e) {
      onNotify((e as Error).message, "error");
    }
  };

  const handleAssignTeammate = async () => {
    if (!assignUserId) return;
    try {
      const updated = await api.assignTicket(
        ticket.id,
        Number(assignUserId),
        currentUser.id
      );
      onTicketUpdated(updated);
      onNotify("Ticket assignee updated", "success");
    } catch (e) {
      onNotify((e as Error).message, "error");
    }
  };

  const handleRouteProject = async () => {
    if (!assignProjectId) return;
    try {
      const updated = await api.assignProject(
        ticket.id,
        Number(assignProjectId),
        currentUser.id
      );
      onTicketUpdated(updated);
      onNotify("Ticket routed to project lead", "success");
    } catch (e) {
      onNotify((e as Error).message, "error");
    }
  };

  const handleComposerSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (composerMode === "note") {
      if (!noteText.trim()) return;
      setSubmitting(true);
      try {
        const updated = await api.addComment(
          ticket.id,
          currentUser.id,
          noteText.trim()
        );
        onTicketUpdated(updated);
        setNoteText("");
        onNotify("Internal note added", "success");
      } catch (err) {
        onNotify((err as Error).message, "error");
      } finally {
        setSubmitting(false);
      }
      return;
    }

    // Reply mode: Draft Reply when empty, Send reply when filled
    if (!replyText.trim()) {
      setAiBusy(true);
      try {
        const res = await api.draftReply(
          ticket.id,
          draftTone,
          aiSummary?.summary,
          currentUser.name
        );
        if (res.available) {
          setReplyText(res.draft);
        } else {
          onNotify(res.message || "AI suggestion unavailable.", "error");
        }
      } catch (err) {
        onNotify((err as Error).message, "error");
      } finally {
        setAiBusy(false);
      }
      return;
    }

    setSubmitting(true);
    try {
      const updated = await api.sendReply(
        ticket.id,
        currentUser.id,
        replyText.trim(),
        setWaiting
      );
      onTicketUpdated(updated);
      setReplyText("");
      onNotify("Client reply sent", "success");
    } catch (err) {
      onNotify((err as Error).message, "error");
    } finally {
      setSubmitting(false);
    }
  };

  const orderedMessages = [...ticket.messages].sort(
    (a, b) => new Date(a.sent_at).getTime() - new Date(b.sent_at).getTime()
  );
  const initialEmail = orderedMessages[0] ?? null;
  const followUpEntries = [
    ...orderedMessages.slice(1).map((m) => ({
      kind: "message" as const,
      ts: new Date(m.sent_at).getTime(),
      item: m,
    })),
    ...ticket.comments.map((c) => ({
      kind: "comment" as const,
      ts: new Date(c.created_at).getTime(),
      item: c,
    })),
  ].sort((a, b) => a.ts - b.ts);

  const clientProjects = projects.filter(
    (p) => !ticket.client_id || p.client_id === ticket.client_id
  );

  return (
    <div>
      {/* Full-width Header (Section 6.1) */}
      <div style={{ marginBottom: 20 }}>
        <div className="row space-between" style={{ marginBottom: 6 }}>
          <button
            type="button"
            className="btn-text"
            style={{ paddingLeft: 0 }}
            onClick={() => {
              if ((replyText.trim() || noteText.trim()) && !window.confirm("Discard unsent text?")) {
                return;
              }
              onBack();
            }}
          >
            ← Back to tickets
          </button>
          <div className="row" style={{ gap: 8 }}>
            {canManageTickets &&
              ticket.status !== "Resolved" &&
              ticket.status !== "Closed" && (
                <button
                  type="button"
                  className="btn-primary btn-compact"
                  onClick={() => handleStatusChange("Resolved")}
                >
                  Resolve ticket
                </button>
              )}
            <div className="popover-wrap">
              <button
                type="button"
                className="icon-btn"
                aria-label="More ticket actions"
                title="More actions"
                onClick={() => setShowMoreMenu((v) => !v)}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
                  <circle cx="12" cy="5" r="2" />
                  <circle cx="12" cy="12" r="2" />
                  <circle cx="12" cy="19" r="2" />
                </svg>
              </button>
              {showMoreMenu && (
                <div className="popover-panel">
                  <button
                    type="button"
                    className="popover-item"
                    onClick={() => {
                      navigator.clipboard?.writeText(window.location.href);
                      setShowMoreMenu(false);
                      onNotify("Link copied", "info");
                    }}
                  >
                    Copy ticket link
                  </button>
                  {canManageTickets && ticket.status === "Resolved" && (
                    <button
                      type="button"
                      className="popover-item"
                      onClick={() => {
                        setShowMoreMenu(false);
                        handleStatusChange("In progress");
                      }}
                    >
                      Reopen ticket
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>

        <h1
          style={{
            margin: "0 0 8px",
            fontSize: 22,
            lineHeight: "30px",
            fontWeight: 700,
            letterSpacing: "-0.01em",
          }}
        >
          <span className="muted tabular" style={{ fontWeight: 500, marginRight: 8 }}>
            #{ticket.id}
          </span>
          {ticket.subject}
        </h1>

        <div className="row" style={{ gap: 10 }}>
          <span className={statusBadgeClass(ticket.status)}>{ticket.status}</span>
          {ticket.priority && (
            <span className={priorityBadgeClass(ticket.priority)}>
              {ticket.priority}
            </span>
          )}
          {ticket.client_id !== null && (
            <span className="caption">
              {ticket.client_name}
              {ticket.project_name ? ` · ${ticket.project_name}` : ""}
            </span>
          )}
          {ticket.client_id === null && ticket.project_name && (
            <span className="caption">{ticket.project_name}</span>
          )}
          <span className="caption tabular">
            · Created {formatRelativeTime(ticket.created_at)}
          </span>
          <span className="caption tabular">
            · Updated {formatRelativeTime(ticket.updated_at)}
          </span>
        </div>
      </div>

      {/* 2-Column Desktop Layout (Section 6.2) */}
      <div className="detail-grid">
        {/* Left: Conversation + Unified Composer */}
        <div>
          <div className="row space-between" style={{ marginBottom: 14 }}>
            <div className="tabs-bar" style={{ marginBottom: 0, borderBottom: "none" }}>
              <button
                type="button"
                className={`tab-item ${detailTab === "timeline" ? "active" : ""}`}
                onClick={() => setDetailTab("timeline")}
              >
                Conversation{" "}
                <span className="tab-count tabular">
                  ({orderedMessages.length + ticket.comments.length})
                </span>
              </button>
              {canManageTickets && (
                <button
                  type="button"
                  className={`tab-item ${detailTab === "audit" ? "active" : ""}`}
                  onClick={async () => {
                    setDetailTab("audit");
                    try {
                      const events = await api.getTicketAudit(ticket.id, currentUser.id);
                      onTicketUpdated({ ...ticket, audit_events: events });
                    } catch (e) {
                      onNotify((e as Error).message, "error");
                    }
                  }}
                >
                  Audit Trail{" "}
                  <span className="tab-count tabular">
                    ({ticket.audit_events.length})
                  </span>
                </button>
              )}
            </div>

            {detailTab === "timeline" && (
              <button
                type="button"
                className="btn-secondary btn-compact"
                disabled={aiBusy}
                onClick={async () => {
                  setAiBusy(true);
                  try {
                    setAiSummary(await api.summarizeTicket(ticket.id));
                  } catch (e) {
                    onNotify((e as Error).message, "error");
                  } finally {
                    setAiBusy(false);
                  }
                }}
              >
                {aiBusy ? "Summarizing..." : "Summarize thread"}
              </button>
            )}
          </div>

          {aiSummary && detailTab === "timeline" && (
            <div
              className="card-compact"
              style={{
                background: "var(--blue-tint)",
                borderColor: "#BFDBFE",
                marginBottom: 16,
              }}
            >
              <div className="row space-between" style={{ marginBottom: 6 }}>
                <strong style={{ fontSize: 13 }}>Thread summary</strong>
                <span className="badge badge-Waiting-on-client">{aiSummary.label}</span>
              </div>
              {aiSummary.available ? (
                <>
                  <p style={{ margin: "4px 0 8px", fontSize: 14 }}>
                    {aiSummary.summary}
                  </p>
                  {aiSummary.open_questions.length > 0 && (
                    <ul style={{ margin: "0 0 0 18px", padding: 0 }}>
                      {aiSummary.open_questions.map((q, idx) => (
                        <li key={idx} className="caption">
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

          {detailTab === "timeline" && (
            <>
              {/* Initial Customer Email (Section 6.3) */}
              {initialEmail && (
                <div className="msg-card">
                  <div className="msg-header">
                    <div className="row" style={{ gap: 10 }}>
                      <span className="avatar">{getInitials(initialEmail.sender)}</span>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 600 }}>
                          {initialEmail.sender}
                        </div>
                        <div className="caption">Subject: {ticket.subject}</div>
                      </div>
                    </div>
                    <span
                      className="caption tabular"
                      title={new Date(initialEmail.sent_at).toLocaleString()}
                    >
                      {new Date(initialEmail.sent_at).toLocaleString()}
                    </span>
                  </div>
                  <div className="msg-body">{initialEmail.body}</div>
                  {initialEmail.attachments.length > 0 && (
                    <div className="row" style={{ marginTop: 12, gap: 8 }}>
                      {initialEmail.attachments.map((att) => (
                        <span key={att.id} className="attachment-chip">
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                            <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
                          </svg>
                          <a
                            href={getAttachmentUrl(att.id, false)}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {att.file_name}
                          </a>
                          <span className="caption tabular">({att.size} B)</span>
                          <a
                            href={getAttachmentUrl(att.id, true)}
                            download={att.file_name}
                          >
                            Download
                          </a>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Chronological Replies & Internal Notes */}
              {followUpEntries.map((entry) =>
                entry.kind === "message" ? (
                  <div
                    key={`m-${entry.item.id}`}
                    className={`msg-card ${
                      entry.item.direction === "out" ? "agent-reply" : ""
                    }`}
                  >
                    <div className="msg-header">
                      <div className="row" style={{ gap: 10 }}>
                        <span className="avatar avatar-sm">
                          {getInitials(entry.item.sender)}
                        </span>
                        <strong style={{ fontSize: 13 }}>{entry.item.sender}</strong>
                        <span className="badge">
                          {entry.item.direction === "out" ? "Sent reply" : "Customer reply"}
                        </span>
                        {entry.item.matched_by_subject && (
                          <span className="badge badge-Waiting-on-client">
                            Matched by subject
                          </span>
                        )}
                      </div>
                      <span className="caption tabular">
                        {new Date(entry.item.sent_at).toLocaleString()}
                      </span>
                    </div>
                    <div className="msg-body">{entry.item.body}</div>
                    {entry.item.attachments.length > 0 && (
                      <div className="row" style={{ marginTop: 10, gap: 8 }}>
                        {entry.item.attachments.map((att) => (
                          <span key={att.id} className="attachment-chip">
                            <a
                              href={getAttachmentUrl(att.id, false)}
                              target="_blank"
                              rel="noreferrer"
                            >
                              {att.file_name}
                            </a>
                            <span className="caption tabular">({att.size} B)</span>
                            <a
                              href={getAttachmentUrl(att.id, true)}
                              download={att.file_name}
                            >
                              Download
                            </a>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <div key={`c-${entry.item.id}`} className="msg-card internal-note">
                    <div className="msg-header">
                      <div className="row" style={{ gap: 8 }}>
                        <span className="avatar avatar-sm">
                          {getInitials(
                            entry.item.author_name || `User #${entry.item.author_id}`
                          )}
                        </span>
                        <strong style={{ fontSize: 13 }}>
                          {displayName(
                            entry.item.author_name || `User #${entry.item.author_id}`
                          )}
                        </strong>
                        <span className="badge badge-Waiting-on-client">
                          Internal note — team only
                        </span>
                      </div>
                      <span className="caption tabular">
                        {new Date(entry.item.created_at).toLocaleString()}
                      </span>
                    </div>
                    <div className="msg-body">{entry.item.body}</div>
                  </div>
                )
              )}

              {/* Unified Reply / Internal Note Composer (Section 6.4) */}
              <form className="composer-card" onSubmit={handleComposerSubmit}>
                <div className="row space-between" style={{ marginBottom: 12 }}>
                  <div className="composer-modes" role="tablist" aria-label="Composer mode">
                    {canReplyToClient && (
                      <button
                        type="button"
                        role="tab"
                        aria-selected={composerMode === "reply"}
                        className={`composer-mode-btn ${
                          composerMode === "reply" ? "active" : ""
                        }`}
                        onClick={() => setComposerMode("reply")}
                      >
                        Reply to client
                      </button>
                    )}
                    <button
                      type="button"
                      role="tab"
                      aria-selected={composerMode === "note"}
                      className={`composer-mode-btn ${
                        composerMode === "note" ? "active-note" : ""
                      }`}
                      onClick={() => setComposerMode("note")}
                    >
                      Internal note
                    </button>
                  </div>

                  {composerMode === "reply" && canReplyToClient && (
                    <select
                      aria-label="Reply tone"
                      className="control-compact"
                      value={draftTone}
                      onChange={(e) =>
                        setDraftTone(e.target.value as "brief" | "moderate" | "detailed")
                      }
                    >
                      <option value="brief">Brief tone</option>
                      <option value="moderate">Moderate tone</option>
                      <option value="detailed">Detailed tone</option>
                    </select>
                  )}
                </div>

                {composerMode === "reply" ? (
                  <>
                    <textarea
                      aria-label="Reply message"
                      className="control"
                      style={{ width: "100%" }}
                      rows={4}
                      placeholder="Write a reply... (or click Draft Reply to generate with AI)"
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                    />
                    <div className="row space-between" style={{ marginTop: 12 }}>
                      <label className="row caption" style={{ gap: 6 }}>
                        <input
                          type="checkbox"
                          checked={setWaiting}
                          onChange={(e) => setSetWaiting(e.target.checked)}
                        />
                        Set status to Waiting on client
                      </label>
                      <div className="row" style={{ gap: 8 }}>
                        {replyText.trim() && (
                          <button
                            type="button"
                            className="btn-text"
                            onClick={() => setReplyText("")}
                          >
                            Clear
                          </button>
                        )}
                        <button
                          type="submit"
                          className="btn-primary"
                          disabled={aiBusy || submitting}
                        >
                          {submitting
                            ? "Sending..."
                            : replyText.trim()
                            ? "Send reply"
                            : aiBusy
                            ? "Drafting..."
                            : "Draft Reply"}
                        </button>
                      </div>
                    </div>
                  </>
                ) : (
                  <>
                    <textarea
                      aria-label="Internal note"
                      className="control"
                      style={{ width: "100%", background: "var(--warning-bg)" }}
                      rows={3}
                      placeholder="Add an internal note... (never emailed to client)"
                      value={noteText}
                      onChange={(e) => setNoteText(e.target.value)}
                    />
                    <div className="row space-between" style={{ marginTop: 12 }}>
                      <span className="caption">
                        {canReplyToClient
                          ? "Visible only to internal team members."
                          : "Client replies disabled for Team Members unless permitted by Admin."}
                      </span>
                      <button
                        type="submit"
                        className="btn-primary"
                        disabled={!noteText.trim() || submitting}
                      >
                        {submitting ? "Saving..." : "Add note"}
                      </button>
                    </div>
                  </>
                )}
              </form>
            </>
          )}

          {detailTab === "audit" && (
            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              <div className="row" style={{ padding: "14px 16px", borderBottom: "1px solid var(--border)" }}>
                <input
                  aria-label="Filter by event type"
                  className="control-compact"
                  placeholder="Filter by event..."
                  value={auditTypeFilter}
                  onChange={(e) => setAuditTypeFilter(e.target.value)}
                />
                <input
                  aria-label="Filter by actor"
                  className="control-compact"
                  placeholder="Filter by actor..."
                  value={auditActorFilter}
                  onChange={(e) => setAuditActorFilter(e.target.value)}
                />
              </div>
              <table>
                <thead>
                  <tr>
                    <th style={{ width: "22%" }}>Time</th>
                    <th style={{ width: "18%" }}>Actor</th>
                    <th style={{ width: "20%" }}>Event</th>
                    <th style={{ width: "40%" }}>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {ticket.audit_events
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
                        <td className="caption tabular">
                          {new Date(ev.created_at).toLocaleString()}
                        </td>
                        <td>{displayName(ev.actor)}</td>
                        <td>
                          <span className="badge">
                            {ev.event_type.replace(/_/g, " ")}
                          </span>
                        </td>
                        <td>{formatAuditDetails(ev)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Right: Properties Sidebar (Section 6.2) */}
        <aside className="properties-card" aria-label="Ticket properties">
          <div className="prop-group">
            <span className="prop-label">Status</span>
            {canManageTickets ? (
              <select
                aria-label="Ticket status"
                className="control"
                style={{ width: "100%" }}
                value={ticket.status}
                onChange={(e) => handleStatusChange(e.target.value as TicketStatus)}
              >
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            ) : (
              <span className={statusBadgeClass(ticket.status)}>{ticket.status}</span>
            )}
          </div>

          <div className="prop-group">
            <span className="prop-label">Priority</span>
            {canManageTickets && !isPriorityLocked ? (
              <select
                aria-label="Ticket priority"
                className="control"
                style={{ width: "100%" }}
                value={ticket.priority || ""}
                onChange={(e) => {
                  if (e.target.value) {
                    handlePriorityChange(
                      e.target.value as "low" | "medium" | "high" | "urgent"
                    );
                  }
                }}
              >
                {!ticket.priority && <option value="">Select priority</option>}
                {TRIAGE_PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p.charAt(0).toUpperCase() + p.slice(1)}
                  </option>
                ))}
              </select>
            ) : (
              <div className="row" style={{ gap: 8 }}>
                <span className={priorityBadgeClass(ticket.priority)}>
                  {ticket.priority
                    ? ticket.priority.charAt(0).toUpperCase() + ticket.priority.slice(1)
                    : "Not set"}
                </span>
                {isPriorityLocked && (
                  <span className="caption">Locked ({ticket.status})</span>
                )}
              </div>
            )}
          </div>

          {isAdmin && (
            <div className="prop-group">
              <span className="prop-label">Assign to Project Lead</span>
              <div className="row" style={{ gap: 8, marginBottom: 10 }}>
                {ticket.assignments.length === 0 ? (
                  <span className="muted">Unassigned</span>
                ) : (
                  <>
                    <span className="avatar avatar-sm">
                      {getInitials(ticket.assignments[0].user_name)}
                    </span>
                    <span style={{ fontSize: 14, fontWeight: 500 }}>
                      {displayName(ticket.assignments[0].user_name)}
                    </span>
                  </>
                )}
              </div>
              {clientProjects.length > 0 && (
                <div style={{ display: "grid", gap: 8, marginBottom: 10 }}>
                  <select
                    aria-label="Select project"
                    className="control"
                    style={{ width: "100%" }}
                    value={assignProjectId}
                    onChange={(e) => setAssignProjectId(e.target.value)}
                  >
                    {clientProjects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.lead_name ? displayName(p.lead_name) : "No lead"})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn-secondary btn-compact"
                    style={{ width: "100%" }}
                    onClick={handleRouteProject}
                  >
                    Assign
                  </button>
                </div>
              )}
              {availableLeads.length > 0 && (
                <div style={{ display: "grid", gap: 8 }}>
                  <select
                    aria-label="Change project lead"
                    className="control"
                    style={{ width: "100%" }}
                    value={assignLeadId}
                    onChange={(e) => setAssignLeadId(e.target.value)}
                  >
                    {availableLeads.map((l) => (
                      <option key={l.id} value={l.id}>
                        {displayName(l.name)}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn-secondary btn-compact"
                    style={{ width: "100%" }}
                    onClick={async () => {
                      if (!assignLeadId) return;
                      try {
                        const updated = await api.assignTicket(
                          ticket.id,
                          Number(assignLeadId),
                          currentUser.id
                        );
                        onTicketUpdated(updated);
                        onNotify("Project lead updated", "success");
                      } catch (e) {
                        onNotify((e as Error).message, "error");
                      }
                    }}
                  >
                    {currentAssigneeId !== null ? "Change Lead" : "Assign Lead"}
                  </button>
                </div>
              )}
            </div>
          )}

          {!isAdmin && (
            <div className="prop-group">
              <span className="prop-label">Assignee</span>
              <div className="row" style={{ gap: 8, marginBottom: isLead ? 10 : 0 }}>
                {ticket.assignments.length === 0 ? (
                  <span className="muted">Unassigned</span>
                ) : (
                  <>
                    <span className="avatar avatar-sm">
                      {getInitials(ticket.assignments[0].user_name)}
                    </span>
                    <span style={{ fontSize: 14, fontWeight: 500 }}>
                      {displayName(ticket.assignments[0].user_name)}
                    </span>
                  </>
                )}
              </div>
              {isLead && (
                <div style={{ display: "grid", gap: 8 }}>
                  <select
                    aria-label="Select teammate"
                    className="control"
                    style={{ width: "100%" }}
                    value={assignUserId}
                    disabled={availableMembers.length === 0}
                    onChange={(e) => setAssignUserId(e.target.value)}
                  >
                    {availableMembers.length === 0 ? (
                      <option value="">No other project members</option>
                    ) : (
                      availableMembers.map((u) => (
                        <option key={u.id} value={u.id}>
                          {displayName(u.name)}
                        </option>
                      ))
                    )}
                  </select>
                  <button
                    type="button"
                    className="btn-secondary btn-compact"
                    style={{ width: "100%" }}
                    disabled={availableMembers.length === 0}
                    onClick={handleAssignTeammate}
                  >
                    Assign
                  </button>
                </div>
              )}
            </div>
          )}

          {isLead && scopedMembers.length > 0 && (
            <div className="prop-group">
              <span className="prop-label">Member Client Replies</span>
              <div style={{ display: "grid", gap: 6 }}>
                {scopedMembers.map((m) => (
                  <label key={m.id} className="row space-between" style={{ fontSize: 13 }}>
                    <span>{displayName(m.name)}</span>
                    <span className="row" style={{ gap: 6 }}>
                      <input
                        type="checkbox"
                        checked={m.can_reply}
                        onChange={async (e) => {
                          try {
                            const updated = await api.updateUser(currentUser.id, m.id, {
                              can_reply: e.target.checked,
                            });
                            onUsersChange((prev) =>
                              prev.map((x) => (x.id === m.id ? updated : x))
                            );
                            onNotify(
                              `${displayName(m.name)} ${e.target.checked ? "can now" : "cannot"} reply to clients`,
                              "success"
                            );
                          } catch (err) {
                            onNotify((err as Error).message, "error");
                          }
                        }}
                      />
                      <span className="caption">
                        {m.can_reply ? "Allowed" : "Blocked"}
                      </span>
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}

          {canManageTickets && ticket.latest_triage && (
            <div className="prop-group">
              <div className="row space-between" style={{ marginBottom: 6 }}>
                <span className="prop-label" style={{ marginBottom: 0 }}>
                  AI Triage
                </span>
                {ticket.latest_triage.available && !editingTriage && (
                  <button
                    type="button"
                    className="btn-text"
                    onClick={() => setEditingTriage(true)}
                  >
                    Edit
                  </button>
                )}
              </div>
              {!ticket.latest_triage.available ? (
                <span className="caption">
                  {ticket.latest_triage.message || "AI suggestion unavailable."}
                </span>
              ) : !editingTriage ? (
                <div style={{ display: "grid", gap: 8 }}>
                  <div className="row" style={{ gap: 6 }}>
                    <span className="badge">{ticket.latest_triage.category}</span>
                    <span className={priorityBadgeClass(ticket.latest_triage.priority)}>
                      {ticket.latest_triage.priority}
                    </span>
                    <span className="caption tabular">
                      {Math.round((ticket.latest_triage.confidence || 0) * 100)}%
                    </span>
                  </div>
                  {ticket.latest_triage.suggested_assignee_name && (
                    <div className="caption">
                      Suggested:{" "}
                      <strong>
                        {displayName(ticket.latest_triage.suggested_assignee_name)}
                      </strong>
                    </div>
                  )}
                  <button
                    type="button"
                    className="btn-primary btn-compact"
                    style={{ width: "100%" }}
                    onClick={async () => {
                      const updated = await api.confirmTriage(ticket.id, {
                        category: ticket.latest_triage!.category || "Other",
                        priority: ticket.latest_triage!.priority || "medium",
                        assignee_id: ticket.latest_triage!.suggested_assignee_id,
                        actor_id: currentUser.id,
                        accepted_as_suggested: true,
                      });
                      onTicketUpdated(updated);
                      onNotify("AI triage accepted", "success");
                    }}
                  >
                    Accept suggestion
                  </button>
                </div>
              ) : (
                <div style={{ display: "grid", gap: 8 }}>
                  <select
                    aria-label="Category"
                    className="control-compact"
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
                    aria-label="Priority"
                    className="control-compact"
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
                    aria-label="Triage assignee"
                    className="control-compact"
                    value={triageAssignee}
                    onChange={(e) => setTriageAssignee(e.target.value)}
                  >
                    <option value="">No assignee change</option>
                    {teamMembers.map((u) => (
                      <option key={u.id} value={u.id}>
                        {displayName(u.name)}
                      </option>
                    ))}
                  </select>
                  <div className="row" style={{ gap: 6 }}>
                    <button
                      type="button"
                      className="btn-primary btn-compact"
                      style={{ flex: 1 }}
                      onClick={async () => {
                        const updated = await api.confirmTriage(ticket.id, {
                          category: triageCat,
                          priority: triagePrio,
                          assignee_id: triageAssignee ? Number(triageAssignee) : null,
                          actor_id: currentUser.id,
                          accepted_as_suggested: false,
                        });
                        onTicketUpdated(updated);
                        setEditingTriage(false);
                        onNotify("Triage saved", "success");
                      }}
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      className="btn-secondary btn-compact"
                      onClick={() => setEditingTriage(false)}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="prop-group">
            <span className="prop-label">Details</span>
            <div style={{ display: "grid", gap: 6, fontSize: 13 }}>
              <div className="row space-between">
                <span className="muted">Client</span>
                <span>{ticket.client_name}</span>
              </div>
              <div className="row space-between">
                <span className="muted">Project</span>
                <span>{ticket.project_name || "Unassigned"}</span>
              </div>
              <div className="row space-between">
                <span className="muted">Category</span>
                <span>{ticket.category || "—"}</span>
              </div>
              <div className="row space-between">
                <span className="muted">Priority</span>
                <span>{ticket.priority || "—"}</span>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
