import type { AuditEvent } from "./types";

export function displayName(name: string): string {
  return name.replace(/\s*\((?:Admin|Member|Lead|Agent)\)\s*$/i, "").trim() || name;
}

export function getInitials(name: string): string {
  const clean = displayName(name);
  const parts = clean.split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
}

export function formatRelativeTime(iso: string): string {
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

export function statusBadgeClass(status: string): string {
  return `badge badge-${status.replace(/\s+/g, "-")}`;
}

export function priorityBadgeClass(priority: string | null): string {
  if (!priority) return "badge";
  return `badge badge-${priority.toLowerCase()}`;
}

export function formatAuditDetails(ev: AuditEvent): string {
  const p = ev.payload || {};
  switch (ev.event_type) {
    case "ticket_created":
      return `Created from incoming email sent by ${String(p.sender || "unknown")}`;
    case "email_received":
      return p.matched_by_subject
        ? `Reply from ${String(p.sender || "client")} attached via subject match`
        : `Reply from ${String(p.sender || "client")} attached to thread`;
    case "assigned":
      return p.previous_assignee
        ? `Reassigned from ${displayName(String(p.previous_assignee))} to ${displayName(String(p.assignee_name || ""))}`
        : `Assigned to ${displayName(String(p.assignee_name || ""))}`;
    case "project_assigned":
      return `Routed to project "${String(p.project_name || "")}" (Lead: ${displayName(String(p.lead_name || "unassigned"))})`;
    case "status_changed":
      return `Status changed from "${String(p.old_status || "")}" to "${String(p.new_status || "")}"`;
    case "priority_changed":
      return `Priority changed from "${String(p.old_priority || "none")}" to "${String(p.new_priority || "")}"`;
    case "internal_comment_added":
      return "Added an internal team note";
    case "client_reply_sent":
      return `Sent reply to ${String(p.to || "client")} (${String(p.smtp_status || "sent")})`;
    case "ai_triage_accepted":
      return `Accepted AI triage: ${String(p.category || "-")} · ${String(p.priority || "-")}`;
    case "ai_triage_changed":
      return `Updated triage: ${String(p.category || "-")} · ${String(p.priority || "-")}`;
    case "audit_viewed":
      return "Viewed ticket audit log";
    default:
      return Object.entries(p)
        .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
        .join(" · ");
  }
}
