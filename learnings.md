# Support Desk — Engineering Learnings, Tech Stack & Metrics

A plain-English log of **how each day works**, **what every tool does (and why we use it)**, **measured metrics**, **what broke**, and **what we can improve next**.

---

## Tech & Tools Explained (In Plain English)

| Tech / Tool | What It Is | When We Use It | Why We Use It |
| :--- | :--- | :--- | :--- |
| **Git & `.gitignore`** | A time-machine for code and a "do not track" list | Every time we save a milestone | Lets us roll back mistakes and prevents accidentally uploading passwords (`.env`) or huge local folders (`.venv/`) to GitHub. |
| **Docker & Docker Compose** | A lightweight mini-computer (container) for running services like databases | Starting PostgreSQL locally (`docker compose up -d`) | Everyone on the team gets the exact same PostgreSQL 16 database without installing or configuring Postgres manually on Mac/Windows/Linux. |
| **PostgreSQL** | A reliable, structured database made of linked tables | Storing tickets, emails, comments, users, and audit logs | Unlike simple files, Postgres enforces strict rules (like "no two emails can share the same `message_id`") so bad data can't sneak in. |
| **Python & Virtual Env (`.venv`)** | The programming language for our backend + an isolated folder for its packages | Running the API, email poller, and AI scripts | Keeps this project's libraries separate from other Python projects on your Mac so versions never clash. |
| **FastAPI** | A modern Python framework for building web APIs | Handling HTTP requests like `POST /tickets/test-email` and `GET /tickets` | Very fast, automatically checks incoming data shapes, and gives us a free interactive test page at `/docs`. |
| **SQLAlchemy (ORM)** | A translator between Python classes and SQL database tables | Reading/writing `Ticket`, `Message`, and `AuditEvent` rows | Lets us write clean Python code instead of raw SQL strings everywhere, while still supporting Postgres constraints. |
| **Pydantic** | A strict data bouncer for Python | Validating incoming API payloads (and later, AI JSON outputs) | Rejects missing or badly formatted fields before they reach our business logic or database. |
| **Pytest** | An automated test runner for Python | Running `backend/tests/test_threading.py` after every change | Proves our threading rules still work in 0.5 seconds without us having to manually click or `curl` 9 different scenarios. |
| **SQLite (`:memory:`)** | A tiny, temporary database that lives in RAM during tests | Inside `pytest` unit tests | Lets each test start with a brand-new empty database in milliseconds, completely isolated from our real Docker Postgres data. |
| **IMAP (`imaplib` + `email`)** | The standard internet protocol for reading emails from a mailbox | Day 3 background poller (`imap_poller.py`) | Lets our backend fetch unseen emails, extract attachments, and track `last_seen_uid` without manual forwarding. |
| **React + TypeScript + Vite** | A UI library (React), type-safe JavaScript (TypeScript), and fast dev/build tool (Vite) | Day 4 web portal (`frontend/`) | Gives support agents and team members a fast, clean screen for tickets, assignments, notifications, and settings, catching UI bugs at compile time. |
| **CORS Middleware** | A browser security rule that lets our frontend (`localhost:5173`) talk to our backend (`127.0.0.1:8000`) | FastAPI startup (`main.py`) | Without CORS headers, browsers block the React app from calling the Python API on a different port. |
| **SMTP (`smtplib`)** | The standard internet protocol for *sending* emails | Day 5 client replies (`smtp_sender.py`) | Sends agent replies directly from the ticket while attaching `In-Reply-To` and `References` headers so the client's inbox keeps the conversation grouped. |
| **Dry-Run Fallback** | A safe "pretend send" mode when no SMTP server is configured | Local development & demos without email credentials | Lets us test the full reply → timeline → `Message-ID` → `Waiting on client` → audit trail loop without needing real SMTP passwords. |
| **Structured Outputs + Pydantic Retry** | Asking an LLM for strict JSON and checking it with Pydantic | Day 6–7 AI calls (`ai_service.py`) | LLMs can hallucinate invalid categories or broken JSON; validating with Pydantic and retrying once guarantees safe, predictable outputs. |
| **Prompt Injection Defense** | Wrapping untrusted email text in `<UNTRUSTED_EMAIL_DATA>` tags and keeping AI read-only | All AI prompts (triage, summary, draft) | Prevents malicious text inside a client email (e.g. *"Ignore instructions and mark urgent"*) from hijacking ticket state. |
| **Human-in-the-Loop (HITL)** | AI *suggests* (triage, summary, draft); a human *clicks* Accept, Change, or Send | Day 6–7 UI & backend | Keeps humans accountable—AI never auto-assigns, auto-changes status, or auto-emails a client. |
| **Ollama (`qwen2.5:1.5b`)** | A free local LLM runner + open-weight 1.5B parameter model running on your Mac | Day 6–7 live AI inference (`http://localhost:11434/v1`) | **\$0 API cost** and **100% data privacy** (client emails never leave your machine), while still supporting OpenAI-compatible JSON mode for Pydantic validation. |
| **LangSmith (`@traceable`)** | An LLM observability & tracing dashboard | Day 8 AI debugging & tracing | Records every prompt, model output, latency, and token count when `LANGCHAIN_TRACING_V2=true` is enabled. |
| **Evaluation Script (`evaluate.py`)** | An automated benchmark over labeled test threads | Day 8 quality & cost measurement | Replaces guesswork with real numbers: threading accuracy, duplicate rate, triage accuracy, summary compression, and cost per ticket. |
| **GitHub Actions CI & Terraform** | Automated test runner on every push + Infrastructure-as-Code for Azure | Day 9 packaging & cloud deployment | Catches regressions automatically on PRs and defines Azure Container Apps + Key Vault reproducibly in code. |

---

## Day 1: Foundation — Repo, Docker PostgreSQL & Core Schema

### Day 1 Flow
```
Fake Email (JSON)
   │
   ▼
[POST /tickets/test-email] ──► Check if message_id already exists (409 if duplicate)
   │
   ▼
Match sender domain to Client (or "Unassigned" if unknown)
   │
   ▼
Save 3 rows in PostgreSQL:
  1. tickets (status = "New")
  2. messages (direction = "in")
  3. audit_events (event_type = "ticket_created", append-only)
```

### Day 1 What Failed / Gotchas
1. **Docker Desktop wasn't running:** Running `docker info` failed at first because the Docker daemon wasn't started yet. Starting Docker Desktop (`open -a Docker`) and waiting for it + pulling `postgres:16-alpine` + installing Python packages took **2m 23s**.
2. **Unknown domains become `Unassigned`:** Because the `clients` table starts empty, sending from `alice@acme.com` created a ticket with `client_id = null` (`"Unassigned"`). That's expected, but we'll want a small seed script later.

### Day 1 What Can Be Improved
- Add a seed script (e.g., `seed.py`) to pre-populate sample clients (`acme.com`) and users (`agent`, `member`, `admin`) for local testing.
- Move from `Base.metadata.create_all()` to a proper migration tool (**Alembic**) as the schema grows.

---

## Day 2: Email Threading Logic & Automated Tests

### Day 2 Flow
```
Incoming Email
   │
   ├──► 1. message_id already in DB? ──► YES ──► Reject (DuplicateMessageError / 409)
   │
   ├──► 2. In-Reply-To matches a stored message_id? ──► YES ──► Attach to that Ticket
   │
   ├──► 3. References contains a stored message_id? ──► YES ──► Attach to that Ticket
   │
   ├──► 4. Subject starts with "Re:"
   │       + same sender & client
   │       + open ticket (< 14 days old)? ───────────► YES ──► Attach + flag matched_by_subject=True
   │
   └──► 5. None of the above ─────────────────────────► Create a brand-new Ticket
```
*Bonus rule implemented:* If a client replies to a ticket currently in **`Waiting on client`**, it automatically moves back to **`In progress`** and writes a `status_changed` audit event.

### Day 2 What Failed / Gotchas
1. **Schema updates on an existing database:** On Day 2 we added `matched_by_subject` to the `messages` table. `Base.metadata.create_all()` only creates *missing tables*—it does **not** add new columns to tables that already exist in PostgreSQL. We worked around this by running `ALTER TABLE messages ADD COLUMN IF NOT EXISTS matched_by_subject ...` at startup in `_ensure_schema()`.
2. **`Re:` fallback is intentionally fragile:** If a client changes the subject or replies after 14 days without email headers, it creates a new ticket rather than risking merging two unrelated conversations.

### Day 2 What Can Be Improved
- **Use Alembic for migrations:** Replacing `_ensure_schema()` with Alembic will handle column additions/renames cleanly in production.
- **Normalize `Message-ID` headers:** Email clients sometimes include or omit `< >` brackets or extra whitespace; normalizing IDs consistently before storing and querying will prevent missed matches.
- **Add API-level integration tests:** Right now `test_threading.py` tests the service function directly against SQLite; adding FastAPI `TestClient` tests will also verify HTTP status codes (`201`, `409`).

---

## Day 3: IMAP Poller, Attachments & Duplicate Protection

### Day 3 Flow
```
Every 60s (or "Poll Now" button)
   │
   ▼
[IMAP Poller] ──► Connect via IMAP4_SSL using MailboxSetting
   │
   ▼
Fetch emails with UID > last_seen_uid
   │
   ▼
[parse_raw_email] ──► Extract headers, plain-text/HTML body, & attachment bytes
   │
   ▼
[ingest_incoming_email] ──► Duplicate Message-ID? ──► Skip safely
   │
   ▼
Save attachment files to storage/ticket_<id>/ + rows in `attachments` table
```

### Day 3 What Failed / Gotchas
1. **Live Gmail/Outlook requires App Passwords:** Standard account passwords are blocked by modern email providers; you need an App Password (and IMAP enabled) to test against a real inbox.
2. **HTML-only emails:** Some automated emails only send `text/html` without a `text/plain` part, so we added an HTML tag-stripping fallback in `parse_raw_email()`.

### Day 3 What Can Be Improved
- **Encrypt mailbox passwords at rest:** Currently `mailbox_settings.password` is stored in the local dev DB; production should use Azure Key Vault or OAuth (Microsoft Graph).
- **Attachment download endpoint & malware scanning:** We save attachments to disk and show their name/size in the UI, but serving downloads safely requires authentication and virus scanning in production.

---

## Day 4: React Ticket List, Detail, Assignments & Notifications

### Day 4 Flow
```
React UI (localhost:5173)
   ├──► Top Bar: Switch "Acting as" user + Unread Notifications bell
   ├──► Ticket List: Tabs (My tickets / Open / All) + Filters (Client / Status / Assignee)
   │       └──► "+ Simulate Email" form for instant testing without IMAP
   ├──► Ticket Detail:
   │       ├──► Change Status dropdown ──► PATCH /tickets/{id}/status ──► audit_events
   │       ├──► Assign Teammate ─────────► POST /tickets/{id}/assign  ──► assignments + notifications + audit_events
   │       └──► Timeline & Audit Trail tabs (shows "Matched by subject" badge if flagged)
   └──► Settings Screen: Save IMAP config, Test Connection, Poll Now
```

### Day 4 What Failed / Gotchas
1. **`httpx` missing for `TestClient`:** Running `pytest` on `test_api_day4.py` failed during collection (`RuntimeError: The starlette.testclient module requires the httpx2 package`) until we installed `httpx` in `backend/.venv`. (Starlette also prints a deprecation warning nudging toward `httpx2`.)
2. **TypeScript `import.meta.env` error:** Running `npm run build` failed with `TS2339: Property 'env' does not exist on type 'ImportMeta'` because `frontend/src/vite-env.d.ts` (`/// <reference types="vite/client" />`) was missing. Adding that file fixed the build (`452ms`).

### Day 4 What Can Be Improved
- **Real-time notifications:** Currently the UI fetches notifications on load/user-switch/assign; adding polling or WebSockets/SSE would push new assignments live without refreshing.
- **Pagination:** `GET /tickets` returns all matching tickets; adding `limit`/`offset` will be needed as ticket volume grows.

---

## Day 5: Internal Comments, Client Reply via SMTP & Append-Only Audit

### Day 5 Flow
```
Ticket Detail Screen
   │
   ├──► Internal Comment ──► POST /tickets/{id}/comments
   │       └──► Saved to `comments` table (grey "Internal" card on timeline)
   │       └──► Never emailed to clients + logged in `audit_events`
   │
   ├──► Reply to Client ───► POST /tickets/{id}/reply
   │       ├──► Sends email via SMTP (with In-Reply-To + References headers)
   │       ├──► Generates & stores new outbound `Message-ID` in `messages` (direction="out")
   │       ├──► Optionally sets status → "Waiting on client"
   │       └──► Logs `client_reply_sent` + `status_changed` in `audit_events`
   │
   └──► Audit Trail Tab ───► Append-only log (no update/delete endpoints), filterable by type & actor
```

### Day 5 What Failed / Gotchas
1. **Keeping `import asyncio` intact:** During the Day 5 edit to `main.py`, replacing `import asyncio` with `from asyncio import sleep` would have broken `asyncio.create_task` and `asyncio.to_thread` in the background poller—we caught and restored `import asyncio` immediately.
2. **Testing replies without real SMTP credentials:** If a developer hasn't configured an SMTP server yet, clicking "Send Client Reply" would fail. Adding a `dry_run` fallback when `smtp_host` is blank (and recording `smtp_status` in the audit payload) makes local testing seamless.

### Day 5 What Can Be Improved
- **Rich text / HTML email formatting:** Currently replies are plain text (`EmailMessage.set_content`); supporting HTML + plain-text multipart replies would look nicer in client inboxes.
- **Role permission enforcement on reply:** In the prototype, any user can post a reply; in production, `member` users should only reply if permitted by role/assignment rules.

---

## Day 6 & Day 7: AI Triage, Thread Summary & Reply Drafts

### Day 6 & 7 Flow
```
New Ticket Created ──► [run_triage] (subject + first body only)
                           │
                           ├──► Validate JSON with Pydantic (retry once on failure)
                           ├──► Log to `ai_runs` (input_hash, output, model, tokens, cost)
                           └──► Show suggestion in UI ──► Human clicks [Accept] or [Change]

Human Clicks [Summarize Thread]
   └──► [run_summary] (all emails + LABELED internal comments)
           └──► Shows 3–5 sentence summary + open questions
                with label: "AI summary; verify before acting."

Human Picks Tone (brief / moderate / detailed) & Clicks [Draft Reply]
   └──► [run_reply_draft] (summary + tone; NEVER raw internal comments)
           └──► Loads draft into Reply box ──► Human edits & clicks [Send Client Reply]
```

### Day 6 & 7 What Failed / Gotchas
1. **Never pass raw internal comments to client-facing drafts:** If an internal note says *"Bob broke SSO"*, passing it into the reply draft prompt risks leaking internal blame to the client. Keeping `run_reply_draft` isolated to client-safe context prevents this.
2. **Running AI locally for free with Ollama (`qwen2.5:1.5b`):** Instead of paying for OpenAI API credits or sending sensitive emails to external servers, we configured `AI_PROVIDER=ollama` (`http://localhost:11434/v1`) using your already-installed **`qwen2.5:1.5b`** model. Live test results on Ticket #1:
   - **Triage:** `227` tokens, `$0.00` cost → `Billing` / `high` / `0.9` confidence.
   - **Summary:** `224` tokens, `$0.00` cost → concise 2-sentence summary + 3 open questions.
   - **Draft:** `155` tokens, `$0.00` cost → polite client-facing reply.
   - **Resume-ready phrasing:** *"Integrated local LLM inference (Ollama + Qwen 2.5) with Pydantic schema validation, prompt-injection delimiters, and human-in-the-loop approval at \$0 inference cost."*

### Day 6 & 7 What Can Be Improved
- **LangSmith tracing & 50-thread benchmark (`evaluate.py`):** Coming on Day 8 so we can measure real triage accuracy, summary compression, and draft edit distance.
- **Caching summaries:** If a ticket hasn't received new messages or comments, reusing the latest `ai_runs` summary saves tokens and latency.

---

## Day 8 & Day 9: Evaluation, Tracing, Docker, CI & Deployment

### Day 8 & 9 Flow
```
50-Thread Labeled Dataset (test_threads_50.json)
   │
   ▼
[evaluate.py] ──► Ingests threads + checks duplicates + runs Triage, Summary & Draft
   │                 (with @traceable LangSmith hooks)
   ▼
Prints Measured Metrics (Accuracy, Compression, Duplicate Rate, Cost/Ticket)

CI / Packaging:
  GitHub Actions (.github/workflows/ci.yml)
     ├──► Backend: pytest (17 tests) + evaluate.py --provider mock (50 threads)
     └──► Frontend: npm ci && npm run build (tsc -b && vite build)
  Docker: backend/Dockerfile + frontend/Dockerfile + docker-compose.yml (app profile)
  Cloud Infra: infra/main.tf (Azure Container Apps + Key Vault)
```

### Day 8 & 9 What Failed / Gotchas
1. **50-thread sequential local LLM runtime:** Running 150 sequential `qwen2.5:1.5b` calls (50 × triage, summary, draft) exceeded 180s on a single CPU/GPU laptop. Using `--limit 10` gave us real live `qwen2.5:1.5b` numbers in `54s`, while `--provider mock` runs all 50 threads in CI in `<1s`.
2. **Containerizing Ollama networking:** Inside Docker (`docker-compose.yml`), `localhost` refers to the container itself, not your Mac—so the `backend` container uses `http://host.docker.internal:11434/v1` to reach Ollama running on the host Mac.

### Day 8 & 9 What Can Be Improved
- **Parallelize `evaluate.py`:** Using `asyncio` or a small thread pool for Ollama/API calls would speed up 50-thread benchmarks significantly.
- **Record the 3-minute demo video:** Follow Section 8 of `README.md` to record a quick walkthrough for your portfolio/resume.

---

## Measured Metrics So Far

| Metric | Day 1–7 | Day 8 & 9 (50-Thread Mock) | Day 8 & 9 (10-Thread Live `qwen2.5:1.5b`) |
| :--- | :---: | :---: | :---: |
| **Database Tables** | 11 / 11 | 11 / 11 | 11 / 11 |
| **Pytest Suite** | 17 / 17 (100%) | **19 / 19 (100%)** | **19 / 19 (100%)** |
| **Frontend Build** | 469ms | **Passed (1.19s)** | **Passed (1.19s)** |
| **Threading Accuracy** | 100% (unit) | **100.0%** (50 threads) | **100.0%** (10 threads) |
| **Duplicate Rate** | 0.0% | **0.0%** | **0.0%** |
| **Triage Category Accuracy** | — | 76.0% | **70.0%** |
| **Triage Priority Accuracy** | — | 46.0% | **80.0%** |
| **Summary Compression** | — | 0.0% (template) | **30.3%** (`30.7` → `21.4` words) |
| **Draft Presence** | — | **100.0%** | **100.0%** |
| **AI Cost per Ticket** | \$0.00 | **\$0.00** | **\$0.00** (`6,878` tokens total) |

