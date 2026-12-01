# AgentForge — Phase 1: What We Built (In Plain English)

## The Big Picture

AgentForge is a platform that lets companies build, deploy, and manage their own AI agents — think of them as specialised virtual assistants — for areas like finance and healthcare.

**Phase 1 was about laying the foundation.** Before you can build a house, you need a solid base, plumbing, and electrical wiring. That's what Phase 1 delivered: all the invisible infrastructure that everything else will stand on.

---

## Component by Component

### 1. Configuration (`config.py`) — "The Settings Panel"

**What it is:** A single place where all settings live — database connection, security keys, OpenAI API key, server address.

**How it works:** The app reads a `.env` file (like a settings sheet) on startup. Every part of the system pulls settings from this one source instead of hard-coding values. Change one setting in `.env`, and the whole app adapts.

**Why it matters:** You never need to edit code to change the database, swap environments, or update a key. It also keeps secrets out of the code.

---

### 2. Database Connection (`database.py`) — "The Filing Cabinet"

**What it is:** The bridge between the Python app and PostgreSQL (the database where all data lives).

**How it works:** Think of it as a librarian. When the app needs to save or fetch data, it asks the "librarian" for a session. The librarian hands it one, the app does its work, and the session closes automatically — no leaks, no forgotten connections.

**Why it matters:** This is the foundation every feature will use to save and retrieve data. Without it, nothing persists.

---

### 3. Data Models (`models/`) — "The Database Blueprint"

These are the six tables the system uses. Think of them as the **forms and folders** the system keeps:

| Model | Simple Name | What It Stores |
|---|---|---|
| **User** | Registered People | Username, email, encrypted password, roles (admin or user) |
| **Agent** | AI Agents | Name, description, who owns it, domain (finance/healthcare), status (draft, deployed, archived) |
| **AgentConfig** | Agent Settings | LLM parameters, which tools are enabled, workflow rules — one config per agent |
| **AgentLog** | Run History | Every time an agent runs: what was asked, what it answered, and whether it succeeded or failed |
| **AuditLog** | User Activity Log | Every meaningful action: logins, agent creation, deploys, deletions — for security and compliance |
| **AgentTemplate** | Agent Templates | Pre-built starter agents (e.g. "Clinical Summarizer") that users can clone and customise |

**Why it matters:** This is the data backbone. Every future feature — creating agents, running them, tracking logs — writes to these tables.

---

### 4. Structured Logging (`logging_config.py`) — "The System Diary"

**What it is:** Every event in the system is recorded as a structured JSON line — like a timestamped receipt.

**How it works:** Instead of messy text logs, every entry has a consistent format: timestamp, severity level, which part of the app it came from, and the message. Errors also include the full stack trace.

**Why it matters:** When something goes wrong in production, engineers can search, filter, and correlate logs quickly. It's also essential for compliance audits.

---

### 5. Global Middleware (`middleware.py`) — "The Front Desk"

**What it is:** A set of rules that run on every single API request before it reaches any feature code.

**How it works:** It handles four things:
- **CORS** — Allows the Streamlit UI to talk to the API from the browser
- **Input Validation** — If someone sends bad data, return a clean "Bad Request" (400) instead of a cryptic error
- **HTTP Errors** — Standardise every error response so the UI can handle them gracefully
- **Unexpected Crashes** — If something breaks, return "Internal Server Error" (500) and log the full details instead of crashing

**Why it matters:** It's the safety net. Even if a developer forgets to handle an edge case, the middleware catches it and returns a clean response.

---

### 6. FastAPI Entry Point (`main.py`) — "The App Starter"

**What it is:** The file that boots the entire backend when the server starts.

**How it works:** On startup it:
1. Initialises the structured logger
2. Creates database tables automatically (in development) or relies on Alembic migrations (in production)
3. Registers all middleware
4. Starts listening for requests on port 8000

It also provides two health-check endpoints (`/health` and `/`) so orchestrators can confirm the app is alive.

**Why it matters:** Without this, nothing starts. It's the main door.

---

### 7. Streamlit UI Entry Point (`ui/app.py`) — "The Front Door"

**What it is:** The starting point of the visual interface users will interact with.

**How it works:** It sets up the page title, icon, and layout. Currently it shows a "coming soon" message — the full UI will be built in later phases, talking to the FastAPI backend through REST calls only.

**Why it matters:** This is the face of the product. Users never interact with the database or AI directly — they go through this UI.

---

### 8. Docker & Docker Compose — "The One-Command Setup"

**What it is:** Two files (`Dockerfile` and `docker-compose.yml`) that package everything into containers.

**How it works:**
- The **Dockerfile** describes how to build the app image (install Python, install dependencies, copy code)
- The **docker-compose.yml** describes three containers that work together:
  - **PostgreSQL** — the database
  - **FastAPI** — the backend (port 8000)
  - **Streamlit** — the frontend (port 8501)

Run `docker-compose up` and all three start together, connected and ready.

**Why it matters:** Any developer (or interviewer) can run `docker-compose up` on a fresh machine and have the entire system working in minutes — no manual setup, no "works on my machine" problems.

---

### 9. Git Ignore (`.gitignore`) — "What Stays Private"

**What it is:** A rules file that tells Git which files to ignore.

**Why it matters:** It ensures `.env` files (with passwords and API keys), cache files, and logs never get accidentally committed. It's a basic but critical security measure.

---

### 10. Alembic Migrations (`alembic/`) — "The Database Version Control"

**What it is:** A system for managing database schema changes over time.

**How it works:** Instead of manually altering database tables, Alembic tracks each change as a numbered migration file. Running `alembic upgrade head` applies all pending changes in order. It's like `git` for the database.

**Why it matters:** In production, you can't just "recreate the database." Alembic lets you safely evolve the schema without losing data.

---

## How It All Fits Together

```
User opens browser → Streamlit UI (port 8501)
                              │ REST calls
                          FastAPI Backend (port 8000)
                         ╱              │
            Structured Logs            PostgreSQL Database
           (JSON to stdout)         (users, agents, logs, templates)
```

- The **UI** never talks to the database directly — it goes through the API.
- The **API** is stateless — it doesn't hold anything in memory between requests.
- The **database** is the single source of truth.
- **Logging** captures everything for debugging and compliance.

---

## What Phase 1 Sets Up for the Future

| Future Phase | Built On Top Of |
|---|---|
| Authentication & RBAC | User model, config (SECRET_KEY) |
| Agent Orchestration | Agent model, AgentConfig, database |
| REST API Routes | Database connection, middleware, models |
| Agent Library | AgentTemplate model |
| Audit & Compliance | AuditLog, AgentLog, structured logging |
| Streamlit Frontend | UI entry point, CORS middleware |
| Production Deployment | Docker, Alembic, config |

**Phase 1 is complete.** Every piece is tested, Docker-ready, and following the project's architecture rules. The foundation is solid — now we can build features on it with confidence.
