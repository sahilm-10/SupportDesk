import { useCallback, useEffect, useState } from "react";
import { api, getStoredToken, setStoredToken } from "./api";
import { AdminSettingsPage } from "./components/AdminSettingsPage";
import { TicketDetailsPage } from "./components/TicketDetailsPage";
import { TicketsPage } from "./components/TicketsPage";
import type {
  Client,
  MailboxSettings,
  NotificationItem,
  Project,
  Ticket,
  TicketDetail,
  User,
} from "./types";
import { displayName, formatRelativeTime, getInitials } from "./utils";

interface ToastState {
  message: string;
  kind: "success" | "error" | "info";
}

export default function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);

  const [view, setView] = useState<"tickets" | "settings">("tickets");
  const [users, setUsers] = useState<User[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);

  // Tickets state (separate loading, error, and data)
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [ticketsLoading, setTicketsLoading] = useState(false);
  const [ticketsError, setTicketsError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedTicket, setSelectedTicket] = useState<TicketDetail | null>(null);

  // Notifications & menus
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [showNotifs, setShowNotifs] = useState(false);
  const [showUserMenu, setShowUserMenu] = useState(false);

  // New ticket (Simulate Email) modal
  const [showNewTicketModal, setShowNewTicketModal] = useState(false);
  const [simSender, setSimSender] = useState("alice@acme.com");
  const [simSubject, setSimSubject] = useState("");
  const [simBody, setSimBody] = useState("");
  const [simReplyTo, setSimReplyTo] = useState("");
  const [simBusy, setSimBusy] = useState(false);

  // Mailbox settings
  const [mailbox, setMailbox] = useState<MailboxSettings | null>(null);

  // Toast
  const [toast, setToast] = useState<ToastState | null>(null);

  const notify = useCallback(
    (message: string, kind: "success" | "error" | "info" = "info") => {
      setToast({ message, kind });
    },
    []
  );

  useEffect(() => {
    if (!toast) return;
    const ms = toast.kind === "error" ? 4500 : 2800;
    const t = setTimeout(() => setToast(null), ms);
    return () => clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (!(e.target as HTMLElement).closest(".popover-wrap")) {
        setShowNotifs(false);
        setShowUserMenu(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setShowNotifs(false);
        setShowUserMenu(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEsc);
    };
  }, []);

  const isAdmin = currentUser?.role === "admin";
  const isLead = currentUser?.role === "lead";
  const isMember = currentUser?.role === "member";
  const canManageTickets = isAdmin || isLead;
  const teamMembers = users.filter((u) => u.role === "member");

  const loadTickets = useCallback(async () => {
    if (!currentUser) return;
    setTicketsLoading(true);
    setTicketsError(null);
    try {
      const data = await api.getTickets({
        tab: isMember ? "my" : "all",
        userId: currentUser.id,
      });
      setTickets(data);
    } catch (e) {
      setTicketsError((e as Error).message || "Failed to fetch tickets");
    } finally {
      setTicketsLoading(false);
    }
  }, [currentUser, isMember]);

  const loadNotifications = useCallback(async () => {
    if (!currentUser) return;
    try {
      setNotifications(await api.getNotifications(currentUser.id));
    } catch {
      // ignore initial notification error
    }
  }, [currentUser]);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setAuthChecked(true);
      return;
    }
    api
      .me()
      .then((u) => setCurrentUser(u))
      .catch(() => setStoredToken(null))
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    if (!currentUser) return;
    Promise.all([api.getUsers(), api.getClients(), api.getProjects()])
      .then(([u, c, p]) => {
        setUsers(u);
        setClients(c);
        setProjects(p);
      })
      .catch((e) => notify((e as Error).message, "error"));
  }, [currentUser, notify]);

  useEffect(() => {
    loadTickets();
    loadNotifications();
  }, [loadTickets, loadNotifications]);

  useEffect(() => {
    if (view === "settings" && isAdmin) {
      api
        .getMailboxSettings()
        .then(setMailbox)
        .catch((e) => notify((e as Error).message, "error"));
    }
  }, [view, isAdmin, notify]);

  const openTicket = async (id: number) => {
    if (!currentUser) return;
    try {
      const detail = await api.getTicketDetail(id, currentUser.id);
      setSelectedTicket(detail);
      setView("tickets");
    } catch (e) {
      notify((e as Error).message, "error");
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

  const handleCreateTestTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    setSimBusy(true);
    try {
      await api.sendTestEmail({
        sender: simSender,
        subject: simSubject,
        body: simBody,
        in_reply_to: simReplyTo || undefined,
      });
      setSimSubject("");
      setSimBody("");
      setSimReplyTo("");
      setShowNewTicketModal(false);
      notify("Ticket created from simulated email", "success");
      loadTickets();
    } catch (err) {
      notify((err as Error).message, "error");
    } finally {
      setSimBusy(false);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setLoginError(null);
      const res = await api.login(loginEmail, loginPassword);
      setStoredToken(res.access_token);
      setCurrentUser(res.user);
      setSelectedTicket(null);
      setView("tickets");
    } catch (err) {
      setLoginError((err as Error).message);
    }
  };

  const handleLogout = () => {
    setStoredToken(null);
    setCurrentUser(null);
    setSelectedTicket(null);
    setShowUserMenu(false);
    setTickets([]);
    setNotifications([]);
  };

  if (!authChecked) {
    return (
      <div className="page-content muted" style={{ maxWidth: 420, margin: "80px auto" }}>
        Checking session...
      </div>
    );
  }

  if (!currentUser) {
    return (
      <div style={{ maxWidth: 420, margin: "96px auto", padding: "0 20px" }}>
        <div className="card" style={{ padding: "28px 30px" }}>
          <div className="row" style={{ gap: 10, marginBottom: 8 }}>
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--brand)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 18v-6a9 9 0 0 1 18 0v6" />
              <path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z" />
            </svg>
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700 }}>Support Desk</h1>
          </div>
          <p className="muted" style={{ margin: "0 0 20px" }}>
            Sign in with your email and password to continue.
          </p>
          {loginError && (
            <div
              role="alert"
              style={{
                background: "var(--danger-bg)",
                color: "var(--danger-text)",
                padding: "10px 12px",
                borderRadius: "var(--radius-control)",
                fontSize: 13,
                marginBottom: 14,
              }}
            >
              {loginError}
            </div>
          )}
          <form onSubmit={handleLogin} style={{ display: "grid", gap: 12 }}>
            <div>
              <label className="prop-label" htmlFor="login-email">Email</label>
              <input
                id="login-email"
                type="email"
                required
                className="control"
                style={{ width: "100%" }}
                placeholder="you@company.com"
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
              />
            </div>
            <div>
              <label className="prop-label" htmlFor="login-pass">Password</label>
              <input
                id="login-pass"
                type="password"
                required
                className="control"
                style={{ width: "100%" }}
                placeholder="Enter password"
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
              />
            </div>
            <button type="submit" className="btn-primary" style={{ marginTop: 4 }}>
              Sign In
            </button>
          </form>
        </div>
      </div>
    );
  }

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  return (
    <div className="app-shell">
      {/* Slim Left Sidebar (Section 4.1) */}
      <aside className="sidebar" aria-label="Primary navigation">
        <div>
          <div className="sidebar-brand">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--brand)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 18v-6a9 9 0 0 1 18 0v6" />
              <path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z" />
            </svg>
            <span>Support Desk</span>
          </div>

          <nav className="sidebar-nav">
            <button
              type="button"
              className={`sidebar-link ${view === "tickets" ? "active" : ""}`}
              onClick={() => {
                setView("tickets");
                setSelectedTicket(null);
              }}
            >
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z" />
                <path d="M13 5v2" />
                <path d="M13 17v2" />
                <path d="M13 11v2" />
              </svg>
              <span>Tickets</span>
            </button>

            {isAdmin && (
              <button
                type="button"
                className={`sidebar-link ${view === "settings" ? "active" : ""}`}
                onClick={() => {
                  setView("settings");
                  setSelectedTicket(null);
                }}
              >
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="3" />
                  <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
                </svg>
                <span>Admin & Settings</span>
              </button>
            )}
          </nav>
        </div>

        <div className="sidebar-footer">
          <div className="row" style={{ gap: 10, padding: "4px 6px" }}>
            <span className="avatar">{getInitials(currentUser.name)}</span>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="truncate-one" style={{ fontSize: 13, fontWeight: 600 }}>
                {displayName(currentUser.name)}
              </div>
              <div className="online-status">
                <span className="online-dot" aria-hidden="true" />
                <span>Online</span>
              </div>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content Column */}
      <div className="main-column">
        {/* Top Utility Bar (Section 4.2) */}
        <header className="utility-bar">
          <div className="global-search">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <input
              type="search"
              aria-label="Global search"
              placeholder="Search tickets, clients, or subjects..."
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                if (view !== "tickets") setView("tickets");
                if (selectedTicket) setSelectedTicket(null);
              }}
            />
          </div>

          <div className="row" style={{ gap: 10 }}>
            <div className="popover-wrap">
              <button
                type="button"
                className="icon-btn"
                aria-label="Notifications"
                title="Notifications"
                onClick={() => {
                  setShowNotifs((v) => !v);
                  setShowUserMenu(false);
                }}
              >
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
                  <path d="M13.73 21a2 2 0 0 1-3.46 0" />
                </svg>
                {unreadCount > 0 && <span className="bell-badge tabular">{unreadCount}</span>}
              </button>
              {showNotifs && (
                <div className="popover-panel" style={{ width: 320, maxHeight: 360, overflowY: "auto" }}>
                  {notifications.length === 0 ? (
                    <div className="popover-item muted">No notifications yet.</div>
                  ) : (
                    notifications.map((n) => (
                      <button
                        key={n.id}
                        type="button"
                        className={`popover-item ${n.is_read ? "" : "unread"}`}
                        onClick={() => handleNotificationClick(n)}
                      >
                        <div>{n.message}</div>
                        <div className="caption tabular" style={{ marginTop: 2 }}>
                          {formatRelativeTime(n.created_at)}
                        </div>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>

            <div className="popover-wrap">
              <button
                type="button"
                className="btn-secondary btn-compact"
                aria-label="Account menu"
                onClick={() => {
                  setShowUserMenu((v) => !v);
                  setShowNotifs(false);
                }}
              >
                <span className="avatar avatar-sm">{getInitials(currentUser.name)}</span>
                <span>{displayName(currentUser.name)}</span>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
                  <circle cx="12" cy="5" r="2" />
                  <circle cx="12" cy="12" r="2" />
                  <circle cx="12" cy="19" r="2" />
                </svg>
              </button>
              {showUserMenu && (
                <div className="popover-panel">
                  <button type="button" className="popover-item" onClick={handleLogout}>
                    Sign Out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="page-content">
          {view === "settings" && isAdmin && (
            <AdminSettingsPage
              currentUserId={currentUser.id}
              mailbox={mailbox}
              onMailboxChange={setMailbox}
              users={users}
              onUsersChange={setUsers}
              clients={clients}
              onClientsChange={setClients}
              projects={projects}
              onProjectsChange={setProjects}
              onPolledTickets={loadTickets}
              onNotify={notify}
            />
          )}

          {view === "tickets" && !selectedTicket && (
            <TicketsPage
              tickets={tickets}
              loading={ticketsLoading}
              loadError={ticketsError}
              onRetry={loadTickets}
              clients={clients}
              teamMembers={teamMembers}
              isMember={isMember}
              canManageTickets={canManageTickets}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              onOpenTicket={openTicket}
              onOpenNewTicketModal={() => setShowNewTicketModal(true)}
            />
          )}

          {view === "tickets" && selectedTicket && (
            <TicketDetailsPage
              ticket={selectedTicket}
              currentUser={currentUser}
              users={users}
              onUsersChange={setUsers}
              projects={projects}
              onBack={() => setSelectedTicket(null)}
              onTicketUpdated={(updated) => {
                setSelectedTicket(updated);
                loadTickets();
                loadNotifications();
              }}
              onNotify={notify}
            />
          )}
        </main>
      </div>

      {/* New Ticket (Simulate Email) Modal */}
      {showNewTicketModal && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="new-ticket-title"
          onClick={() => setShowNewTicketModal(false)}
        >
          <div className="modal-box" onClick={(e) => e.stopPropagation()}>
            <div className="row space-between" style={{ marginBottom: 14 }}>
              <h2 id="new-ticket-title" className="section-heading">
                Simulate incoming email
              </h2>
              <button
                type="button"
                className="btn-text"
                onClick={() => setShowNewTicketModal(false)}
              >
                Close
              </button>
            </div>
            <form onSubmit={handleCreateTestTicket} style={{ display: "grid", gap: 12 }}>
              <div>
                <label className="prop-label" htmlFor="sim-sender">Sender email</label>
                <input
                  id="sim-sender"
                  required
                  className="control"
                  style={{ width: "100%" }}
                  value={simSender}
                  onChange={(e) => setSimSender(e.target.value)}
                />
              </div>
              <div>
                <label className="prop-label" htmlFor="sim-subject">Subject</label>
                <input
                  id="sim-subject"
                  required
                  className="control"
                  style={{ width: "100%" }}
                  placeholder="Cannot export monthly invoice PDF"
                  value={simSubject}
                  onChange={(e) => setSimSubject(e.target.value)}
                />
              </div>
              <div>
                <label className="prop-label" htmlFor="sim-reply-to">
                  In-Reply-To (optional)
                </label>
                <input
                  id="sim-reply-to"
                  className="control"
                  style={{ width: "100%" }}
                  placeholder="<message-id@domain>"
                  value={simReplyTo}
                  onChange={(e) => setSimReplyTo(e.target.value)}
                />
              </div>
              <div>
                <label className="prop-label" htmlFor="sim-body">Body</label>
                <textarea
                  id="sim-body"
                  required
                  rows={4}
                  className="control"
                  style={{ width: "100%" }}
                  placeholder="Describe the client issue..."
                  value={simBody}
                  onChange={(e) => setSimBody(e.target.value)}
                />
              </div>
              <div className="row" style={{ justifyContent: "flex-end", marginTop: 4 }}>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setShowNewTicketModal(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="btn-primary" disabled={simBusy}>
                  {simBusy ? "Creating..." : "Create ticket"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Toast Notification (Section 8 & 11) */}
      {toast && (
        <div
          className={`toast ${toast.kind}`}
          role="status"
          aria-live="polite"
        >
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  );
}
