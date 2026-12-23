# Support Desk — Complete Project Explanation, Architecture, Flow & Metrics

> **Core Principle:** **AI suggests, people decide.**  
> Support Desk is an Email-to-Ticket portal with **local AI triage (`Ollama + qwen2.5:1.5b`)**, multi-client/multi-project routing, role-based access control (`admin`, `lead`, `member`), attachment handling, and an append-only audit trail.

---

## 1. What Problem It Solves

In many teams, client support arrives in a shared mailbox and breaks down into manual forwarding, lost context in chat, and duplicate tracking:
- **Support / Admins** manually read emails, guess ownership, and forward threads.
- **Project Leads & Team Members** receive forwarded emails without history or visibility into internal notes.
- **Clients** repeat themselves and wait longer for replies.
- **No audit trail** exists to show who changed status, who replied, or when.

**Support Desk** sits between the shared mailbox and the team:
1. Automatically turns incoming emails into trackable tickets (`IMAP` poller or `/tickets/test-email`).
2. Keeps replies on the **same ticket** using email headers (`Message-ID`, `In-Reply-To`, `References`) and a 14-day `Re:` fallback.
3. Routes tickets cleanly: **Admin → Project Lead → Project Team Member**.
4. Separates **internal team notes** (amber, never emailed) from **client replies** (sent via `SMTP` with thread headers).
5. Uses a **free, private local LLM (`qwen2.5:1.5b` via Ollama)** to suggest triage, summarize threads, and draft replies—always requiring human confirmation before saving or sending.

---

## 2. End-to-End System Flow

### A. System Architecture
```
Browser (http://localhost:5173)
   │  Clean Minimal React + TypeScript UI
   ▼
FastAPI Backend (http://127.0.0.1:8000)
   ├──► Auth & RBAC (PBKDF2 passwords + HMAC-SHA256 Bearer tokens)
   ├──► Threading Engine (Message-ID dedup → In-Reply-To → References → 14d Re:)
   ├──► IMAP Poller (60s loop + UID tracking) & Attachment Storage (storage/ticket_<id>/)
   ├──► SMTP Sender (threaded replies + dry_run fallback)
   ├──► Local AI Layer (Ollama qwen2.5:1.5b + Pydantic validation + LangSmith hooks)
   │
   ▼
PostgreSQL 16 in Docker (port 5432) — 13 tables + append-only audit_events
```

### B. Email Ingestion & Threading Flow
```
Incoming Email (IMAP Poll every 60s, "Poll Now", or "+ New ticket" simulation)
   │
   ├──► 1. Does Message-ID already exist? ──► YES ──► Skip (Duplicate protection)
   │
   ├──► 2. In-Reply-To matches stored message_id? ──► Attach to that Ticket
   │
   ├──► 3. References matches stored message_id? ───► Attach to that Ticket
   │
   ├──► 4. Subject starts with "Re:" + same sender & client + open (<14 days)?
   │       └──► YES ──► Attach + flag matched_by_subject = True
   │
   └──► 5. None matched ──► Create NEW Ticket (status = "New")
                             ├──► Match sender domain to Client (or "Unassigned")
                             ├──► Save attachments to storage/ticket_<id>/
                             ├──► Run AI Triage (suggests category/priority/member)
                             └──► Log `ticket_created` in audit_events

* Bonus Rule: If a client replies to a ticket in "Waiting on client",
              status automatically moves back to "In progress".
```

### C. Multi-Client, Multi-Project Routing Flow
```
Admin (jordan@supportdesk.local)
   │  Filters by Client (Acme Corp / Globex) & inspects ticket
   │  Selects a Project (e.g., "Billing Portal") and clicks [Assign]
   ▼
Project Lead (maya@supportdesk.local)
   │  Receives in-app notification & sees ticket under her project
   │  Selects a team member belonging to THAT project (e.g., Alex) and clicks [Assign]
   ▼
Team Member (alex@supportdesk.local)
   │  Receives in-app notification & sees ticket in "My tickets"
   │  Adds Internal Notes, runs Summarize Thread, and (if permitted) drafts & sends reply
```

### D. AI Assistance & Human-in-the-Loop Flow
1. **AI Triage (`run_triage`):** Runs on new ticket creation using `subject` + first body only (no attachments). Outputs strict JSON validated by Pydantic (`TriageOutput`: `category`, `priority`, `suggested_assignee_id` from `member` users only, `confidence`). Never auto-applies—Admin/Lead clicks **Accept** or **Edit**.
2. **Thread Summary (`run_summary`):** Triggered on click (**Summarize thread**). Reads all emails + **explicitly labeled** internal notes (`[INTERNAL COMMENT - DO NOT SHARE WITH CLIENT]`). Displays 3–5 sentences + open questions with the badge **`"AI summary; verify before acting."`**
3. **Thread-Aware Reply Draft (`run_reply_draft`):** Triggered on click (**Draft Reply**). Reads the **full chronological email thread** (`<EMAIL_THREAD>`) + optional summary + selected tone (`brief`, `moderate`, `detailed`), while **strictly excluding internal notes**. Populates the composer and switches the button to **Send reply**—nothing ever sends without a human click.

---

## 3. Role-Based Access Control (RBAC)

| Capability | `admin` (Jordan) | `lead` (Maya) | `member` (Alex / Priya) |
| :--- | :---: | :---: | :---: |
| **Login & Bearer Token Auth** | Yes | Yes | Yes |
| **Tickets Visible** | All tickets | Assigned or led-project tickets | Only assigned tickets (`My tickets`) |
| **Filter by Client / Status / Priority** | Yes | Yes | Yes (within own tickets) |
| **Assign to Project Lead** | Yes | No | No |
| **Assign to Project Team Member** | No (routes to Lead) | Yes (project members only) | No |
| **Change Ticket Status / Resolve** | Yes | Yes | Read-only |
| **AI Triage Accept / Edit** | Yes | Yes | Hidden |
| **AI Summarize Thread** | Yes | Yes | Yes |
| **Internal Notes** | Yes | Yes | Yes |
| **Draft & Send Client Reply** | Yes | Yes | Only if `can_reply` enabled by Admin |
| **Audit Trail (Plain Text)** | Yes (`audit_viewed` logged) | Yes (`audit_viewed` logged) | Hidden (`403`) |
| **Admin & Settings** (IMAP/SMTP, Users, Clients, Projects) | Yes | Hidden (`403`) | Hidden (`403`) |

---

## 4. Database Schema (13 Tables in PostgreSQL)

Defined in [models.py](file:///Users/sahil/Desktop/SupportDesk/backend/app/models.py):
1. **`clients`**: `id`, `name`, `email_domain` (unique)
2. **`projects`**: `id`, `client_id`, `name`, `lead_id`
3. **`project_members`**: `id`, `project_id`, `user_id`
4. **`users`**: `id`, `name`, `email` (unique), `password_hash` (salted PBKDF2), `role` (`admin` | `lead` | `member`), `can_reply`
5. **`tickets`**: `id`, `client_id`, `project_id`, `subject`, `status` (`CHECK` constraint on fixed 5 statuses), `priority`, `category`, `created_at`, `updated_at`
6. **`messages`**: `id`, `ticket_id`, `direction` (`in`/`out`), `sender`, `message_id` (unique), `in_reply_to`, `references`, `body`, `matched_by_subject`, `sent_at`
7. **`attachments`**: `id`, `message_id`, `file_name`, `size`, `storage_path`
8. **`comments`**: `id`, `ticket_id`, `author_id`, `body`, `created_at` (internal only)
9. **`assignments`**: `id`, `ticket_id`, `user_id`, `added_by`, `added_at` (single active assignee enforced per ticket)
10. **`audit_events`**: `id`, `ticket_id`, `actor`, `event_type`, `payload` (JSON), `created_at` (append-only; no update/delete endpoints)
11. **`ai_runs`**: `id`, `ticket_id`, `feature`, `input_hash`, `output` (JSON), `model`, `tokens`, `cost`, `created_at`
12. **`notifications`**: `id`, `user_id`, `ticket_id`, `message`, `is_read`, `created_at`
13. **`mailbox_settings`**: `id`, `imap_host`, `imap_port`, `username`, `password`, `use_ssl`, `enabled`, `last_seen_uid`, `last_polled_at`, `last_status`, `smtp_host`, `smtp_port`

---

## 5. Tools & Technologies Used

| Layer | Technology | What It Does | Why We Use It |
| :--- | :--- | :--- | :--- |
| **Frontend** | React 19, TypeScript, Vite | Clean Minimal UI (Sidebar, Tickets dashboard, 2-column Ticket Detail, Admin & Settings) | Fast dev loop, strict type-checking (`tsc -b`), clean component modularity |
| **Backend API** | Python 3.14, FastAPI | REST endpoints, auth middleware, lifespan background poller, `FileResponse` attachments | Fast async/sync handling, Pydantic request/response validation, `/docs` Swagger UI |
| **Database & ORM** | PostgreSQL 16 (Docker), SQLAlchemy 2.0 | Persistent relational storage + schema constraints | Enforces `message_id` uniqueness and `status` `CHECK` rules at DB level |
| **Email Protocols** | Python `imaplib`, `email`, `smtplib` | Reads emails/attachments every 60s and sends threaded replies | Standard protocols compatible with Gmail/Outlook App Passwords |
| **Local AI / LLM** | **Ollama (`qwen2.5:1.5b`)** | Runs triage, summaries, and reply drafts locally via `/v1` JSON mode | **\$0 API cost** and **100% privacy** (client emails never leave your machine) |
| **AI Validation** | Pydantic (`validate_with_single_retry`) | Validates LLM JSON outputs; retries once on invalid schema | Prevents hallucinated categories/statuses or malformed JSON from reaching UI |
| **AI Tracing** | LangSmith (`@traceable`) | Optional tracing of prompts, outputs, and latency | Observability for debugging prompts when `LANGCHAIN_TRACING_V2=true` |
| **Auth Security** | `hashlib.pbkdf2_hmac` + `hmac` SHA-256 | Salted password hashing (100k iterations) + signed 24h Bearer tokens | Zero native dependency issues; prevents client-side role/user spoofing |
| **Testing & Eval** | `pytest`, `httpx`, SQLite `:memory:`, `evaluate.py` | 21 automated unit/integration tests + 50-thread benchmark script | Verifies threading, RBAC, attachments, and AI quality quantitatively |
| **CI / Deploy** | Docker, `docker-compose.yml`, GitHub Actions, Terraform | Multi-container build, automated PR checks, Azure Container Apps + Key Vault IaC | Reproducible local/cloud setup and regression safety |

---

## 6. Project File Structure

```
SupportDesk/
├── .github/workflows/ci.yml             # GitHub Actions CI (pytest, evaluate.py mock, vite build)
├── docker-compose.yml                   # Postgres 16 (db) + optional backend & frontend app profile
├── .env / .env.example                  # Local env config (DB URL, AI_PROVIDER=ollama, OLLAMA_MODEL)
├── infra/main.tf                        # Terraform starter for Azure Container Apps + Key Vault
├── README.md                            # Design summary, 9-day build plan, and resume entry
├── learnings.md                         # Day-by-day engineering learnings & layman tech guide
├── PROJECT_OVERVIEW.md                  # This complete architecture, flow & metrics reference
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── evaluate.py                      # Benchmark script for threading, triage, summary & cost
│   ├── eval/
│   │   ├── generate_dataset.py          # Generates 50 labeled synthetic email threads
│   │   └── test_threads_50.json
│   ├── app/
│   │   ├── config.py                    # Pydantic settings (DB, storage, Ollama/OpenAI)
│   │   ├── database.py                  # SQLAlchemy engine & session dependency
│   │   ├── models.py                    # 13 ORM models + DB constraints
│   │   ├── schemas.py                   # Request/response Pydantic models
│   │   ├── main.py                      # FastAPI routes, seed data, background poller
│   │   └── services/
│   │       ├── auth.py                  # PBKDF2 password hashing & HMAC bearer tokens
│   │       ├── threading.py             # Deduplication, header/subject threading, attachment saving
│   │       ├── imap_poller.py           # IMAP fetch, MIME parsing, attachment extraction
│   │       ├── smtp_sender.py           # Threaded SMTP sender + dry_run fallback
│   │       └── ai_service.py            # Ollama/OpenAI/mock inference, Pydantic retry, ai_runs logging
│   └── tests/
│       ├── test_threading.py            # 9 tests: headers, 14d Re:, closed/sender guards, auto-reopen
│       ├── test_imap_poller.py          # 2 tests: multipart attachment extraction & duplicate skip
│       ├── test_api_day4.py             # 1 test: assignment, notification, status, member view
│       ├── test_day5_comments_reply.py  # 2 tests: internal comments, SMTP headers, round-trip, audit
│       ├── test_day6_7_ai.py            # 3 tests: triage HITL, 1x retry, draft note isolation
│       ├── test_role_permissions.py     # 1 test: RBAC 403 checks, can_reply toggle, audit_viewed
│       ├── test_auth.py                 # 1 test: login, /auth/me, token spoof protection
│       └── test_projects_attachments.py # 2 tests: attachment open/download, Admin->Lead->Member flow
└── frontend/
    ├── Dockerfile
    ├── index.html                       # Loads Inter font
    ├── package.json / tsconfig.json / vite.config.ts
    └── src/
        ├── styles.css                   # Clean Minimal CSS design tokens & responsive layout
        ├── types.ts                     # TypeScript interfaces
        ├── api.ts                       # Typed fetch client with Bearer auth & attachment URLs
        ├── utils.ts                     # Name formatting, initials, relative time, plain-text audit
        ├── App.tsx                      # App shell, sidebar, top utility bar, login, modal, toast
        └── components/
            ├── TicketsPage.tsx          # Tabs, search, filters, chips, loading/error/empty states
            ├── TicketDetailsPage.tsx    # 2-column detail, attachments, unified composer, properties
            └── AdminSettingsPage.tsx    # Left sub-nav: Email channels, Users & roles, Clients & projects
```

---

## 7. Measured Metrics & Verification Results

| Check / Metric | Measured Result | Scope / Notes |
| :--- | :---: | :--- |
| **Automated Test Suite (`pytest`)** | **21 / 21 passed (100%)** | Covers threading, IMAP, attachments, auth/RBAC, comments, SMTP, AI retry, projects (`6.23s`) |
| **Frontend Build (`tsc -b && vite build`)** | **Passed (`467ms`)** | Zero TypeScript errors; `279.52 kB` JS + `14.32 kB` CSS |
| **Threading Accuracy (50-thread `evaluate.py`)** | **100.0%** | Tested across `In-Reply-To`, `References`, and 14-day `Re:` fallback |
| **Duplicate Ticket Rate** | **0.0%** | Enforced by `messages.message_id` unique constraint + pre-insert check |
| **Live Local LLM (`qwen2.5:1.5b`, 10-thread eval)** | **70.0%** category / **80.0%** priority | `30.3%` summary word compression (`30.7` → `21.4` words), `100.0%` draft presence (`54s`) |
| **AI Inference Cost per Ticket** | **\$0.00 / ticket** | `6,878` tokens logged locally via Ollama (`0.00` external API spend) |

---

## 8. How to Run & Test

### Startup Sequence
```bash
# 1. Start Docker Desktop & PostgreSQL
open -a Docker
docker compose up -d --wait

# 2. Ensure Ollama is running with qwen2.5:1.5b
ollama serve   # skip if already running

# 3. Start FastAPI Backend
cd backend && ./.venv/bin/uvicorn app.main:app --reload

# 4. Start React Frontend
cd frontend && npm run dev
```
Open **`http://localhost:5173`**.

### Default Login Accounts (Password: `password123`)
- **Admin:** `jordan@supportdesk.local`
- **Project Lead:** `maya@supportdesk.local`
- **Team Members:** `alex@supportdesk.local`, `priya@supportdesk.local`

### Automated Checks
```bash
# Backend unit & integration tests (21 tests)
cd backend && PYTHONPATH=. ./.venv/bin/pytest -v

# 50-thread evaluation (mock) or 10-thread live Ollama evaluation
PYTHONPATH=. ./.venv/bin/python evaluate.py --provider mock
PYTHONPATH=. ./.venv/bin/python evaluate.py --provider ollama --limit 10

# Frontend type-check & production build
cd ../frontend && npm run build
```

---

## 9. Known Limitations (Production Roadmap)
- **IMAP Polling vs. Microsoft Graph:** Prototype polls IMAP every 60s (up to 1-minute delay). Production should use Microsoft Graph webhooks + OAuth / Microsoft Entra ID SSO.
- **Attachment Security:** Files are saved to local `storage/` without antivirus scanning; production should stream to Azure Blob Storage with malware scanning and authenticated attachment endpoints.
- **DB Migrations:** Prototype applies schema additions at startup; production should use **Alembic** migrations.
- **Single-Tenant Prototype:** All clients share one workspace instance with role-based filtering rather than separate tenant databases.
