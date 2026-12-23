import { useMemo, useState } from "react";
import type { Client, Ticket, TicketStatus, User } from "../types";
import {
  displayName,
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
const PRIORITIES = ["low", "medium", "high", "urgent"];
const PAGE_SIZE = 15;

interface TicketsPageProps {
  tickets: Ticket[];
  loading: boolean;
  loadError: string | null;
  onRetry: () => void;
  clients: Client[];
  teamMembers: User[];
  isMember: boolean;
  canManageTickets: boolean;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onOpenTicket: (id: number) => void;
  onOpenNewTicketModal: () => void;
}

type ViewTab = "all" | "open" | "in_progress" | "waiting" | "resolved" | "my";

export function TicketsPage({
  tickets,
  loading,
  loadError,
  onRetry,
  clients,
  teamMembers,
  isMember,
  canManageTickets,
  searchQuery,
  onSearchChange,
  onOpenTicket,
  onOpenNewTicketModal,
}: TicketsPageProps) {
  const [viewTab, setViewTab] = useState<ViewTab>(isMember ? "my" : "all");
  const [filterClientId, setFilterClientId] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterAssigneeId, setFilterAssigneeId] = useState("");
  const [filterPriority, setFilterPriority] = useState("");
  const [page, setPage] = useState(1);

  const counts = useMemo(
    () => ({
      all: tickets.length,
      open: tickets.filter((t) => t.status !== "Resolved" && t.status !== "Closed").length,
      in_progress: tickets.filter((t) => t.status === "In progress").length,
      waiting: tickets.filter((t) => t.status === "Waiting on client").length,
      resolved: tickets.filter((t) => t.status === "Resolved").length,
    }),
    [tickets]
  );

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return tickets.filter((t) => {
      if (viewTab === "open" && (t.status === "Resolved" || t.status === "Closed")) return false;
      if (viewTab === "in_progress" && t.status !== "In progress") return false;
      if (viewTab === "waiting" && t.status !== "Waiting on client") return false;
      if (viewTab === "resolved" && t.status !== "Resolved") return false;

      if (filterClientId && String(t.client_id || "") !== filterClientId) return false;
      if (filterStatus && t.status !== filterStatus) return false;
      if (filterAssigneeId && !t.assignees.some((a) => String(a.id) === filterAssigneeId)) {
        return false;
      }
      if (filterPriority && (t.priority || "").toLowerCase() !== filterPriority) return false;

      if (q) {
        const assigneeText = t.assignees.map((a) => displayName(a.name).toLowerCase()).join(" ");
        const hay = `${t.id} #${t.id} ${t.subject} ${t.client_name} ${t.project_name || ""} ${assigneeText}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [
    tickets,
    viewTab,
    filterClientId,
    filterStatus,
    filterAssigneeId,
    filterPriority,
    searchQuery,
  ]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageRows = filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const activeChips: { label: string; clear: () => void }[] = [];
  if (searchQuery.trim()) {
    activeChips.push({ label: `Search: "${searchQuery}"`, clear: () => onSearchChange("") });
  }
  if (filterClientId) {
    const c = clients.find((x) => String(x.id) === filterClientId);
    activeChips.push({
      label: `Client: ${c?.name || filterClientId}`,
      clear: () => setFilterClientId(""),
    });
  }
  if (filterStatus) {
    activeChips.push({ label: `Status: ${filterStatus}`, clear: () => setFilterStatus("") });
  }
  if (filterAssigneeId) {
    const u = teamMembers.find((x) => String(x.id) === filterAssigneeId);
    activeChips.push({
      label: `Assignee: ${u ? displayName(u.name) : filterAssigneeId}`,
      clear: () => setFilterAssigneeId(""),
    });
  }
  if (filterPriority) {
    activeChips.push({
      label: `Priority: ${filterPriority}`,
      clear: () => setFilterPriority(""),
    });
  }

  const clearAllFilters = () => {
    onSearchChange("");
    setFilterClientId("");
    setFilterStatus("");
    setFilterAssigneeId("");
    setFilterPriority("");
    setPage(1);
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Tickets</h1>
          <p className="page-subtitle tabular">
            {counts.open} open · {counts.all} total
          </p>
        </div>
        {canManageTickets && (
          <button className="btn-primary" onClick={onOpenNewTicketModal}>
            + New ticket
          </button>
        )}
      </div>

      <div className="tabs-bar" role="tablist" aria-label="Ticket views">
        {isMember ? (
          <button
            role="tab"
            aria-selected={true}
            className="tab-item active"
            onClick={() => setViewTab("my")}
          >
            My tickets <span className="tab-count tabular">({counts.all})</span>
          </button>
        ) : (
          (
            [
              { id: "all", label: "All", count: counts.all },
              { id: "open", label: "Open", count: counts.open },
              { id: "in_progress", label: "In progress", count: counts.in_progress },
              { id: "waiting", label: "Waiting", count: counts.waiting },
              { id: "resolved", label: "Resolved", count: counts.resolved },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={viewTab === t.id}
              className={`tab-item ${viewTab === t.id ? "active" : ""}`}
              onClick={() => {
                setViewTab(t.id);
                setPage(1);
              }}
            >
              {t.label} <span className="tab-count tabular">({t.count})</span>
            </button>
          ))
        )}
      </div>

      <div className="filter-toolbar">
        <input
          type="search"
          aria-label="Filter tickets"
          className="control-compact"
          style={{ minWidth: 220, flex: "1 1 220px", maxWidth: 320 }}
          placeholder="Search ticket ID, subject, client..."
          value={searchQuery}
          onChange={(e) => {
            onSearchChange(e.target.value);
            setPage(1);
          }}
        />
        <select
          aria-label="Filter by client"
          className="control-compact"
          value={filterClientId}
          onChange={(e) => {
            setFilterClientId(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by status"
          className="control-compact"
          value={filterStatus}
          onChange={(e) => {
            setFilterStatus(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        {canManageTickets && (
          <select
            aria-label="Filter by assignee"
            className="control-compact"
            value={filterAssigneeId}
            onChange={(e) => {
              setFilterAssigneeId(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All assignees</option>
            {teamMembers.map((u) => (
              <option key={u.id} value={u.id}>
                {displayName(u.name)}
              </option>
            ))}
          </select>
        )}
        <select
          aria-label="Filter by priority"
          className="control-compact"
          value={filterPriority}
          onChange={(e) => {
            setFilterPriority(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All priorities</option>
          {PRIORITIES.map((p) => (
            <option key={p} value={p}>
              {p.charAt(0).toUpperCase() + p.slice(1)}
            </option>
          ))}
        </select>
      </div>

      {activeChips.length > 0 && (
        <div className="chips-row">
          {activeChips.map((chip) => (
            <span key={chip.label} className="filter-chip">
              {chip.label}
              <button
                type="button"
                aria-label={`Remove ${chip.label}`}
                onClick={chip.clear}
              >
                ×
              </button>
            </span>
          ))}
          <button type="button" className="btn-text" onClick={clearAllFilters}>
            Clear filters
          </button>
        </div>
      )}

      {/* Separate Error, Loading, Empty, and Success Table states (Section 5.5) */}
      {loadError ? (
        <div className="card empty-state" role="alert">
          <h2 className="section-heading">We couldn't load tickets</h2>
          <p className="muted" style={{ margin: "6px 0 16px" }}>
            {loadError}
          </p>
          <button type="button" className="btn-primary" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : loading ? (
        <div className="table-wrap" aria-busy="true">
          <table>
            <thead>
              <tr>
                <th style={{ width: "8%" }}>ID</th>
                <th style={{ width: "38%" }}>Subject / Client</th>
                <th style={{ width: "16%" }}>Status</th>
                <th className="col-hide-mobile" style={{ width: "12%" }}>Priority</th>
                <th className="col-hide-mobile" style={{ width: "16%" }}>Assignee</th>
                <th style={{ width: "10%" }}>Updated</th>
              </tr>
            </thead>
            <tbody>
              {[1, 2, 3, 4, 5].map((n) => (
                <tr key={n} style={{ height: 60 }}>
                  <td><div className="skeleton" style={{ width: 32 }} /></td>
                  <td><div className="skeleton" style={{ width: "75%" }} /></td>
                  <td><div className="skeleton" style={{ width: 70 }} /></td>
                  <td className="col-hide-mobile"><div className="skeleton" style={{ width: 55 }} /></td>
                  <td className="col-hide-mobile"><div className="skeleton" style={{ width: 85 }} /></td>
                  <td><div className="skeleton" style={{ width: 45 }} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : filtered.length === 0 ? (
        <div className="card empty-state">
          <h2 className="section-heading">No tickets found</h2>
          <p className="muted" style={{ margin: "6px 0 16px" }}>
            No tickets match your current view or filters.
          </p>
          {activeChips.length > 0 && (
            <button type="button" className="btn-secondary" onClick={clearAllFilters}>
              Clear filters
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th style={{ width: "8%" }}>ID</th>
                  <th style={{ width: "38%" }}>Subject / Client</th>
                  <th style={{ width: "16%" }}>Status</th>
                  <th className="col-hide-mobile" style={{ width: "12%" }}>Priority</th>
                  <th className="col-hide-mobile" style={{ width: "16%" }}>Assignee</th>
                  <th style={{ width: "10%" }}>Updated</th>
                </tr>
              </thead>
              <tbody>
                {pageRows.map((t) => (
                  <tr
                    key={t.id}
                    className="ticket-row"
                    tabIndex={0}
                    onClick={() => onOpenTicket(t.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onOpenTicket(t.id);
                      }
                    }}
                  >
                    <td className="muted tabular">#{t.id}</td>
                    <td>
                      <div
                        className="truncate-one"
                        style={{ fontWeight: 600, color: "var(--text)" }}
                        title={t.subject}
                      >
                        {t.subject}
                      </div>
                      <div className="caption truncate-one">
                        {t.client_name}
                        {t.project_name ? ` · ${t.project_name}` : ""}
                      </div>
                    </td>
                    <td>
                      <span className={statusBadgeClass(t.status)}>{t.status}</span>
                    </td>
                    <td className="col-hide-mobile">
                      {t.priority ? (
                        <span className={priorityBadgeClass(t.priority)}>
                          {t.priority}
                        </span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="col-hide-mobile">
                      {t.assignees.length > 0 ? (
                        <div className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
                          <span className="avatar avatar-sm">
                            {getInitials(t.assignees[0].name)}
                          </span>
                          <span className="truncate-one" style={{ fontSize: 13 }}>
                            {displayName(t.assignees[0].name)}
                          </span>
                        </div>
                      ) : (
                        <span className="muted">Unassigned</span>
                      )}
                    </td>
                    <td
                      className="caption tabular"
                      title={new Date(t.updated_at).toLocaleString()}
                    >
                      {formatRelativeTime(t.updated_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="row space-between" style={{ marginTop: 14 }}>
            <span className="caption tabular">
              Showing {(safePage - 1) * PAGE_SIZE + 1}–
              {Math.min(safePage * PAGE_SIZE, filtered.length)} of {filtered.length} tickets
            </span>
            {totalPages > 1 && (
              <div className="row" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn-secondary btn-compact"
                  disabled={safePage <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </button>
                <span className="caption tabular">
                  Page {safePage} of {totalPages}
                </span>
                <button
                  type="button"
                  className="btn-secondary btn-compact"
                  disabled={safePage >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                >
                  Next
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
