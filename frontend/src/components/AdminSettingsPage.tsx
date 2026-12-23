import { useEffect, useState } from "react";
import { api } from "../api";
import type { Client, MailboxSettings, Project, User } from "../types";
import { displayName } from "../utils";

interface AdminSettingsPageProps {
  currentUserId: number;
  mailbox: MailboxSettings | null;
  onMailboxChange: (m: MailboxSettings) => void;
  users: User[];
  onUsersChange: (fn: (prev: User[]) => User[]) => void;
  clients: Client[];
  onClientsChange: (fn: (prev: Client[]) => Client[]) => void;
  projects: Project[];
  onProjectsChange: (fn: (prev: Project[]) => Project[]) => void;
  onPolledTickets: () => void;
  onNotify: (msg: string, kind?: "success" | "error" | "info") => void;
}

type SettingsTab = "email" | "users" | "projects";

function MemberIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ color: "var(--text-muted)", flexShrink: 0 }}
    >
      <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
      <circle cx="12" cy="7" r="4" />
    </svg>
  );
}

function TeamGroupIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ color: "var(--text-secondary)", flexShrink: 0 }}
    >
      <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </svg>
  );
}

export function AdminSettingsPage({
  currentUserId,
  mailbox,
  onMailboxChange,
  users,
  onUsersChange,
  clients,
  onClientsChange,
  projects,
  onProjectsChange,
  onPolledTickets,
  onNotify,
}: AdminSettingsPageProps) {
  const [section, setSection] = useState<SettingsTab>("email");
  const [imapPassword, setImapPassword] = useState("");
  const [mailboxDirty, setMailboxDirty] = useState(false);

  const [newUserName, setNewUserName] = useState("");
  const [newUserEmail, setNewUserEmail] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("password123");
  const [newUserRole, setNewUserRole] = useState<"member" | "lead" | "admin">("member");
  const [newUserCanReply, setNewUserCanReply] = useState(false);

  const [newClientName, setNewClientName] = useState("");
  const [newClientDomain, setNewClientDomain] = useState("");
  const [newProjClientId, setNewProjClientId] = useState<string>(
    clients[0] ? String(clients[0].id) : ""
  );
  const [newProjName, setNewProjName] = useState("");
  const [newProjLeadId, setNewProjLeadId] = useState<string>(() => {
    const l = users.find((u) => u.role === "lead");
    return l ? String(l.id) : "";
  });
  const [newProjMemberIds, setNewProjMemberIds] = useState<number[]>([]);
  const [openProjectMenuId, setOpenProjectMenuId] = useState<number | "new" | null>(null);

  const teamMembers = users.filter((u) => u.role === "member");
  const projectLeads = users.filter((u) => u.role === "lead");

  useEffect(() => {
    if (!newProjClientId && clients.length > 0) {
      setNewProjClientId(String(clients[0].id));
    }
  }, [clients, newProjClientId]);

  useEffect(() => {
    if (!newProjLeadId && projectLeads.length > 0) {
      setNewProjLeadId(String(projectLeads[0].id));
    }
  }, [projectLeads, newProjLeadId]);

  useEffect(() => {
    if (openProjectMenuId === null) return;
    const handleOutside = (e: MouseEvent) => {
      if (!(e.target as HTMLElement).closest(".popover-wrap")) {
        setOpenProjectMenuId(null);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenProjectMenuId(null);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEsc);
    };
  }, [openProjectMenuId]);

  const handleToggleExistingMember = async (project: Project, memberId: number) => {
    const exists = project.member_ids.includes(memberId);
    const nextIds = exists
      ? project.member_ids.filter((id) => id !== memberId)
      : [...project.member_ids, memberId];
    try {
      const updated = await api.updateProject(currentUserId, project.id, {
        member_ids: nextIds,
      });
      onProjectsChange((prev) =>
        prev.map((p) => (p.id === project.id ? updated : p))
      );
      onNotify(
        exists ? "Removed team member from project" : "Added team member to project",
        "success"
      );
    } catch (e) {
      onNotify((e as Error).message, "error");
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Admin & Settings</h1>
          <p className="page-subtitle">
            Manage email channels, user permissions, clients, and projects.
          </p>
        </div>
      </div>

      {/* Left Settings Sub-navigation + One Main Panel (Section 7) */}
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {(
            [
              { id: "email", label: "Email channels" },
              { id: "users", label: "Users & roles" },
              { id: "projects", label: "Clients & projects" },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              className={`sidebar-link ${section === item.id ? "active" : ""}`}
              onClick={() => {
                setSection(item.id);
                setOpenProjectMenuId(null);
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div>
          {section === "email" && mailbox && (
            <div className="card">
              <div className="row space-between" style={{ marginBottom: 12 }}>
                <div>
                  <h2 className="section-heading">Email channels (IMAP & SMTP)</h2>
                  <p className="muted" style={{ margin: "2px 0 0" }}>
                    Connect a Gmail or Outlook mailbox using an App Password.
                  </p>
                </div>
                {mailboxDirty && (
                  <span className="badge badge-Waiting-on-client">Unsaved changes</span>
                )}
              </div>

              <div style={{ display: "grid", gap: 12, maxWidth: 460 }}>
                <div>
                  <label className="prop-label" htmlFor="imap-host">IMAP Host</label>
                  <input
                    id="imap-host"
                    className="control"
                    style={{ width: "100%" }}
                    placeholder="imap.gmail.com"
                    value={mailbox.imap_host}
                    onChange={(e) => {
                      onMailboxChange({ ...mailbox, imap_host: e.target.value });
                      setMailboxDirty(true);
                    }}
                  />
                </div>
                <div className="row">
                  <div style={{ flex: 1 }}>
                    <label className="prop-label" htmlFor="imap-port">IMAP Port</label>
                    <input
                      id="imap-port"
                      type="number"
                      className="control"
                      style={{ width: "100%" }}
                      value={mailbox.imap_port}
                      onChange={(e) => {
                        onMailboxChange({ ...mailbox, imap_port: Number(e.target.value) });
                        setMailboxDirty(true);
                      }}
                    />
                  </div>
                  <div style={{ flex: 1 }}>
                    <label className="prop-label" htmlFor="smtp-port">SMTP Port</label>
                    <input
                      id="smtp-port"
                      type="number"
                      className="control"
                      style={{ width: "100%" }}
                      value={mailbox.smtp_port}
                      onChange={(e) => {
                        onMailboxChange({ ...mailbox, smtp_port: Number(e.target.value) });
                        setMailboxDirty(true);
                      }}
                    />
                  </div>
                </div>
                <div>
                  <label className="prop-label" htmlFor="smtp-host">SMTP Host</label>
                  <input
                    id="smtp-host"
                    className="control"
                    style={{ width: "100%" }}
                    placeholder="smtp.gmail.com"
                    value={mailbox.smtp_host}
                    onChange={(e) => {
                      onMailboxChange({ ...mailbox, smtp_host: e.target.value });
                      setMailboxDirty(true);
                    }}
                  />
                </div>
                <div>
                  <label className="prop-label" htmlFor="mail-user">Username / Email</label>
                  <input
                    id="mail-user"
                    className="control"
                    style={{ width: "100%" }}
                    value={mailbox.username}
                    onChange={(e) => {
                      onMailboxChange({ ...mailbox, username: e.target.value });
                      setMailboxDirty(true);
                    }}
                  />
                </div>
                <div>
                  <label className="prop-label" htmlFor="mail-pass">App Password</label>
                  <input
                    id="mail-pass"
                    type="password"
                    className="control"
                    style={{ width: "100%" }}
                    placeholder={
                      mailbox.has_password
                        ? "Saved (leave blank to keep)"
                        : "16-character App Password"
                    }
                    value={imapPassword}
                    onChange={(e) => {
                      setImapPassword(e.target.value);
                      setMailboxDirty(true);
                    }}
                  />
                </div>
                <label className="row" style={{ gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={mailbox.enabled}
                    onChange={(e) => {
                      onMailboxChange({ ...mailbox, enabled: e.target.checked });
                      setMailboxDirty(true);
                    }}
                  />
                  <span>Enable automatic 60-second polling</span>
                </label>

                <div className="row" style={{ gap: 8, marginTop: 4 }}>
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={async () => {
                      try {
                        const updated = await api.saveMailboxSettings(currentUserId, {
                          imap_host: mailbox.imap_host,
                          imap_port: mailbox.imap_port,
                          username: mailbox.username,
                          password: imapPassword,
                          use_ssl: mailbox.use_ssl,
                          enabled: mailbox.enabled,
                          smtp_host: mailbox.smtp_host,
                          smtp_port: mailbox.smtp_port,
                        });
                        onMailboxChange(updated);
                        setImapPassword("");
                        setMailboxDirty(false);
                        onNotify("Mailbox settings saved", "success");
                      } catch (e) {
                        onNotify((e as Error).message, "error");
                      }
                    }}
                  >
                    Save
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={async () => {
                      const res = await api.testMailbox(currentUserId);
                      onNotify(res.message, res.ok ? "success" : "error");
                    }}
                  >
                    Test Connection
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={async () => {
                      const res = await api.pollNow(currentUserId);
                      onNotify(`Poll: ${res.status}`, "info");
                      onPolledTickets();
                    }}
                  >
                    Poll Now
                  </button>
                </div>

                <div className="caption tabular">
                  Status: <strong>{mailbox.last_status}</strong> · Last UID: {mailbox.last_seen_uid}
                </div>
              </div>
            </div>
          )}

          {section === "users" && (
            <div className="card">
              <h2 className="section-heading" style={{ marginBottom: 14 }}>
                Users & roles
              </h2>
              <div className="table-wrap" style={{ marginBottom: 18 }}>
                <table>
                  <thead>
                    <tr>
                      <th style={{ width: "26%" }}>Name</th>
                      <th style={{ width: "34%" }}>Email</th>
                      <th style={{ width: "18%" }}>Role</th>
                      <th style={{ width: "22%" }}>Can Reply</th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => (
                      <tr key={u.id}>
                        <td style={{ fontWeight: 500 }}>{displayName(u.name)}</td>
                        <td className="muted">{u.email}</td>
                        <td>
                          <select
                            aria-label={`Role for ${displayName(u.name)}`}
                            className="control-compact"
                            value={u.role}
                            onChange={async (e) => {
                              const updated = await api.updateUser(currentUserId, u.id, {
                                role: e.target.value as "member" | "lead" | "admin",
                              });
                              onUsersChange((prev) =>
                                prev.map((x) => (x.id === u.id ? updated : x))
                              );
                              onNotify("Role updated", "success");
                            }}
                          >
                            <option value="member">Member</option>
                            <option value="lead">Lead</option>
                            <option value="admin">Admin</option>
                          </select>
                        </td>
                        <td>
                          <label className="row" style={{ gap: 6 }}>
                            <input
                              type="checkbox"
                              checked={u.can_reply}
                              disabled={u.role !== "member"}
                              onChange={async (e) => {
                                const updated = await api.updateUser(currentUserId, u.id, {
                                  can_reply: e.target.checked,
                                });
                                onUsersChange((prev) =>
                                  prev.map((x) => (x.id === u.id ? updated : x))
                                );
                                onNotify("Permission updated", "success");
                              }}
                            />
                            <span className="caption">
                              {u.role === "member"
                                ? u.can_reply
                                  ? "Permitted"
                                  : "Blocked"
                                : "Always"}
                            </span>
                          </label>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <form
                className="row"
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    const created = await api.createUser(currentUserId, {
                      name: newUserName,
                      email: newUserEmail,
                      password: newUserPassword,
                      role: newUserRole,
                      can_reply: newUserCanReply,
                    });
                    onUsersChange((prev) => [...prev, created]);
                    setNewUserName("");
                    setNewUserEmail("");
                    setNewUserPassword("password123");
                    onNotify(`Added user ${displayName(created.name)}`, "success");
                  } catch (err) {
                    onNotify((err as Error).message, "error");
                  }
                }}
              >
                <input
                  required
                  className="control-compact"
                  placeholder="Name"
                  value={newUserName}
                  onChange={(e) => setNewUserName(e.target.value)}
                />
                <input
                  required
                  className="control-compact"
                  placeholder="Email"
                  value={newUserEmail}
                  onChange={(e) => setNewUserEmail(e.target.value)}
                />
                <input
                  required
                  type="password"
                  className="control-compact"
                  placeholder="Password"
                  value={newUserPassword}
                  onChange={(e) => setNewUserPassword(e.target.value)}
                />
                <select
                  aria-label="New user role"
                  className="control-compact"
                  value={newUserRole}
                  onChange={(e) =>
                    setNewUserRole(e.target.value as "member" | "lead" | "admin")
                  }
                >
                  <option value="member">Member</option>
                  <option value="lead">Lead</option>
                  <option value="admin">Admin</option>
                </select>
                {newUserRole === "member" && (
                  <label className="row caption" style={{ gap: 6 }}>
                    <input
                      type="checkbox"
                      checked={newUserCanReply}
                      onChange={(e) => setNewUserCanReply(e.target.checked)}
                    />
                    Can reply
                  </label>
                )}
                <button type="submit" className="btn-primary btn-compact">
                  Add user
                </button>
              </form>
            </div>
          )}

          {section === "projects" && (
            <div className="card">
              <h2 className="section-heading" style={{ marginBottom: 12 }}>
                Clients & projects
              </h2>

              <div className="row" style={{ marginBottom: 14, gap: 8 }}>
                {clients.map((c) => (
                  <span key={c.id} className="badge">
                    {c.name} ({c.email_domain})
                  </span>
                ))}
              </div>

              <form
                className="row"
                style={{ marginBottom: 20 }}
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    const created = await api.createClient(currentUserId, {
                      name: newClientName,
                      email_domain: newClientDomain,
                    });
                    onClientsChange((prev) => [...prev, created]);
                    setNewClientName("");
                    setNewClientDomain("");
                    onNotify(`Added client ${created.name}`, "success");
                  } catch (err) {
                    onNotify((err as Error).message, "error");
                  }
                }}
              >
                <input
                  required
                  className="control-compact"
                  placeholder="Client name (e.g. Initech)"
                  value={newClientName}
                  onChange={(e) => setNewClientName(e.target.value)}
                />
                <input
                  required
                  className="control-compact"
                  placeholder="Domain (e.g. initech.com)"
                  value={newClientDomain}
                  onChange={(e) => setNewClientDomain(e.target.value)}
                />
                <button type="submit" className="btn-secondary btn-compact">
                  Add client
                </button>
              </form>

              <div className="table-wrap" style={{ marginBottom: 18, overflow: "visible" }}>
                <table>
                  <thead>
                    <tr>
                      <th style={{ width: "22%" }}>Client</th>
                      <th style={{ width: "24%" }}>Project</th>
                      <th style={{ width: "24%" }}>Project Lead</th>
                      <th style={{ width: "30%" }}>Team Members</th>
                    </tr>
                  </thead>
                  <tbody>
                    {projects.map((p) => (
                      <tr key={p.id}>
                        <td>{p.client_name}</td>
                        <td style={{ fontWeight: 500 }}>{p.name}</td>
                        <td>
                          <select
                            aria-label={`Project lead for ${p.name}`}
                            className="control-compact"
                            style={{ width: "100%" }}
                            value={p.lead_id ? String(p.lead_id) : ""}
                            onChange={async (e) => {
                              try {
                                const updated = await api.updateProject(currentUserId, p.id, {
                                  lead_id: e.target.value ? Number(e.target.value) : null,
                                });
                                onProjectsChange((prev) =>
                                  prev.map((x) => (x.id === p.id ? updated : x))
                                );
                                onNotify("Project lead updated", "success");
                              } catch (err) {
                                onNotify((err as Error).message, "error");
                              }
                            }}
                          >
                            <option value="">No lead</option>
                            {projectLeads.map((l) => (
                              <option key={l.id} value={l.id}>
                                {displayName(l.name)}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <div className="popover-wrap">
                            <button
                              type="button"
                              className="btn-secondary btn-compact"
                              style={{ width: "100%", justifyContent: "space-between" }}
                              aria-expanded={openProjectMenuId === p.id}
                              onClick={() =>
                                setOpenProjectMenuId((cur) => (cur === p.id ? null : p.id))
                              }
                            >
                              <span className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
                                <span className="tabular">
                                  {p.member_ids.length === 0
                                    ? "Select members"
                                    : `${p.member_ids.length} member${p.member_ids.length === 1 ? "" : "s"}`}
                                </span>
                                <TeamGroupIcon />
                              </span>
                              <span aria-hidden="true">▾</span>
                            </button>

                            {openProjectMenuId === p.id && (
                              <div
                                className="popover-panel"
                                style={{
                                  width: 240,
                                  maxHeight: 240,
                                  overflowY: "auto",
                                  top: 38,
                                }}
                              >
                                {teamMembers.length === 0 ? (
                                  <div className="popover-item muted">No team members</div>
                                ) : (
                                  teamMembers.map((m) => {
                                    const assigned = p.member_ids.includes(m.id);
                                    return (
                                      <button
                                        key={m.id}
                                        type="button"
                                        className={`popover-item ${assigned ? "unread" : ""}`}
                                        onClick={() => handleToggleExistingMember(p, m.id)}
                                      >
                                        <div className="row space-between" style={{ gap: 8 }}>
                                          <span className="row" style={{ gap: 6 }}>
                                            <span>{displayName(m.name)}</span>
                                            <MemberIcon />
                                          </span>
                                          <span className="caption">
                                            {assigned ? "✓ Remove" : "+ Add"}
                                          </span>
                                        </div>
                                      </button>
                                    );
                                  })
                                )}
                              </div>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <form
                className="row"
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    const created = await api.createProject(currentUserId, {
                      client_id: Number(newProjClientId),
                      name: newProjName,
                      lead_id: newProjLeadId ? Number(newProjLeadId) : null,
                      member_ids: newProjMemberIds,
                    });
                    onProjectsChange((prev) => [...prev, created]);
                    setNewProjName("");
                    setNewProjMemberIds([]);
                    setOpenProjectMenuId(null);
                    onNotify(`Added project ${created.name}`, "success");
                  } catch (err) {
                    onNotify((err as Error).message, "error");
                  }
                }}
              >
                <select
                  aria-label="New project client"
                  className="control-compact"
                  value={newProjClientId}
                  onChange={(e) => setNewProjClientId(e.target.value)}
                >
                  {clients.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <input
                  required
                  className="control-compact"
                  placeholder="Project name"
                  value={newProjName}
                  onChange={(e) => setNewProjName(e.target.value)}
                />
                <select
                  aria-label="New project lead"
                  className="control-compact"
                  value={newProjLeadId}
                  onChange={(e) => setNewProjLeadId(e.target.value)}
                >
                  <option value="">No lead</option>
                  {projectLeads.map((l) => (
                    <option key={l.id} value={l.id}>
                      Lead: {displayName(l.name)}
                    </option>
                  ))}
                </select>

                <div className="popover-wrap">
                  <button
                    type="button"
                    className="btn-secondary btn-compact"
                    aria-expanded={openProjectMenuId === "new"}
                    onClick={() =>
                      setOpenProjectMenuId((cur) => (cur === "new" ? null : "new"))
                    }
                  >
                    <span className="tabular">
                      Team members ({newProjMemberIds.length})
                    </span>
                    <TeamGroupIcon />
                    <span aria-hidden="true">▾</span>
                  </button>
                  {openProjectMenuId === "new" && (
                    <div
                      className="popover-panel"
                      style={{
                        width: 230,
                        maxHeight: 240,
                        overflowY: "auto",
                        top: 38,
                      }}
                    >
                      {teamMembers.length === 0 ? (
                        <div className="popover-item muted">No team members</div>
                      ) : (
                        teamMembers.map((m) => {
                          const selected = newProjMemberIds.includes(m.id);
                          return (
                            <button
                              key={m.id}
                              type="button"
                              className={`popover-item ${selected ? "unread" : ""}`}
                              onClick={() =>
                                setNewProjMemberIds((prev) =>
                                  selected
                                    ? prev.filter((id) => id !== m.id)
                                    : [...prev, m.id]
                                )
                              }
                            >
                              <div className="row space-between" style={{ gap: 8 }}>
                                <span className="row" style={{ gap: 6 }}>
                                  <span>{displayName(m.name)}</span>
                                  <MemberIcon />
                                </span>
                                <span className="caption">
                                  {selected ? "✓ Selected" : "+ Add"}
                                </span>
                              </div>
                            </button>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>

                <button type="submit" className="btn-primary btn-compact">
                  Add project
                </button>
              </form>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
