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

## Measured Metrics So Far

| Metric | Day 1 | Day 2 | Notes |
| :--- | :---: | :---: | :--- |
| **Database Tables Created** | 9 / 9 | 9 / 9 | `clients`, `users`, `tickets`, `messages`, `attachments`, `comments`, `assignments`, `audit_events`, `ai_runs` |
| **Unit Tests Passing (`pytest`)** | — | **9 / 9 (100%)** | Executed in `0.50s` covering headers, `Re:` fallback, 14-day/closed guards, duplicates, and status auto-reopen |
| **Threading Accuracy (Unit Suite)** | — | **100%** (9/9 scenarios) | Synthetic unit scenarios; 50-thread `evaluate.py` benchmark comes on Day 8 |
| **Duplicate Protection** | Verified | Verified (`409 Conflict`) | Enforced by both app check and Postgres `UNIQUE` constraint on `messages.message_id` |
