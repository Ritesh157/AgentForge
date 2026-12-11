# AgentForge — Phase 7 Infra Design Evolution

> **Phase 7 — Streamlit Frontend**
>
> Traces the infrastructure evolution **per sub-task**: from the faceless
> Phase 6 topology (three containers, browser-to-API only) to the final
> Phase 7 topology where the Streamlit UI container becomes the first
> real service consumer — and the platform gets its only **second internal
> service hop** (ui → api → postgres / OpenAI).
>
> Companion docs:
> - `internal/design_evolution/Phase7_Project_System_Design_Evolution.md` —
>   what each component does (application view).
> - `internal/Infra_design_evolution/Phase6_Infra_design_evolution.md` —
>   the starting topology this phase builds on.

---

## Phase 7 — Streamlit Frontend

| Sub-task | Component | Infra Impact |
|---|---|---|
| P7-1 | UI Scaffold | None new — the `ui` container already existed (placeholder since P5); scaffold ships inside the same image |
| P7-2 | Login / Register | UI container starts making real API calls (`/auth/*`, `/users/me`) over Docker DNS |
| P7-3 | Agent Builder | More UI→API traffic (`/api/library/`, `/api/agents/`, deploy) — same hop |
| P7-4 | Agent Library | Import/export traffic + file download handled entirely inside the UI container |
| P7-5 | Agent Management | UI now **polls** run status — repeat UI→API requests, no new container |
| P7-6 | Profile & Admin Panel | Two more UI→API endpoints (`PUT /users/me`, `GET /users`) — same hop |

**The headline:** Phase 7 adds **zero containers, zero ports, zero volumes,
zero env vars**. The topology was built in Phase 5 (`docker-compose.yml` with
`postgres`, `api`, `ui`) and kept intact in Phase 6. What changed is the
*role* of the `ui` container: from placeholder to a live service consumer,
turning the compose stack from "one app, two doors" into a genuine three-tier
service chain — **browser → ui → api → (db, OpenAI)**.

---

## Starting Point — Topology at End of Phase 6

Three containers on the Compose default bridge network; the browser talked
directly to the API; the UI container ran but only showed login placeholders.

```mermaid
graph TB
    subgraph Host ["Developer machine — published ports"]
        P8000["localhost:8000 → api"]
        P8501["localhost:8501 → ui"]
        P5432["localhost:5432 → db (dev only)"]
    end

    subgraph Net ["Docker Compose default bridge network"]
        subgraph DB ["agentforge-db — postgres:16-alpine :5432"]
            Tables["6 tables (coded-text logs)"]
            Vol["pgdata volume"]
        end
        subgraph API ["agentforge-api — uvicorn :8000"]
            Routers["routers + JWT/RBAC"]
            Exec["AgentExecutor + PHIMasker\n+ 11 skills (P6)"]
        end
        subgraph UI ["agentforge-ui — streamlit :8501"]
            Place["login placeholders only\n(no real API calls yet)"]
        end
    end

    OpenAI["OpenAI API (external HTTPS :443)\nmasked text only"]
    Browser["Browser / Postman"]

    Browser --> P8000 --> Routers
    Browser -.->|"idle — placeholders"| P8501
    P5432 -.-> Tables
    Routers --> Tables
    Tables --> Vol
    Exec --> OpenAI

    style Place fill:#f8d7da
    style Exec fill:#d4edda
```

**Key facts inherited:**

- `docker-compose.yml` already defines all three services with correct
  ordering: `api` `depends_on: postgres`, `ui` `depends_on: api`.
- The `ui` service runs `streamlit run ui/app.py --server.port 8501
  --server.headless true` from the **same image** as the API (one
  `Dockerfile`, one build context — `COPY . .` ships `app/` and `ui/`
  together).
- The UI reaches the API by **Docker DNS name** (`api`), never by IP.
- The API is the **only** container allowed egress (OpenAI over HTTPS).

---

### 7.1 — After P7-1 · The Scaffold Inside the Existing Container

**What changed infrastructurally**

- **`ui/app.py`, `ui/api_client.py`, `ui/session.py`, `ui/navigation.py`**
  ship in the existing `ui` container — no compose edit was needed. The
  `sys.path` insertion in `app.py` makes `import ui.*` work both under
  `streamlit run ui/app.py` (Docker) and locally.
- **Base-URL wiring** — `APIClient` reads `API_BASE_URL` from the environment,
  defaulting to `http://localhost:8000`. That default is correct for
  *local* development (UI and API run as two processes on the host); in
  Docker the container simply sets `API_BASE_URL=http://api:8000`. This one
  line is what makes the same UI code work in both worlds without
  recompilation.

**Key infra decisions**

1. **One image, two run commands** — the `Dockerfile` builds the backend
   image; the `ui` service reuses it and overrides `command:` to launch
   Streamlit instead of uvicorn. Fewer images to build, version and scan.
2. **Twelve-factor config** — the only environment-dependent value in the UI
   is the API base URL; secrets (JWT `SECRET_KEY`, `OPENAI_API_KEY`) stay
   exclusively on the API container. The UI holds *no* credentials of its
   own — only the user's per-session JWT.

```mermaid
graph LR
    subgraph UIc ["agentforge-ui container :8501"]
        App["ui/app.py\n(entry + page router)"]
        Client["api_client.APIClient\nbase_url = $API_BASE_URL\n(default localhost:8000)"]
    end

    subgraph APIC ["agentforge-api container :8000"]
        Uvicorn["uvicorn"]
    end

    App --> Client -->|"http://api:8000\n(Docker DNS)"| Uvicorn

    style UIc fill:#d4edda
```
---

### 7.2 — After P7-2 · The UI Becomes a Real Service Consumer

Login/register turn the `ui` container's previously idle network position
into active traffic. Every browser session now produces a chain of
container-to-container calls:

```mermaid
sequenceDiagram
    participant B as Browser
    participant UI as agentforge-ui :8501
    participant API as agentforge-api :8000

    B->>UI: POST login form (localhost:8501)
    UI->>API: POST /auth/login (Docker DNS)
    API-->>UI: {access_token, refresh_token}
    UI->>API: GET /users/me + Bearer token
    API-->>UI: profile {username, roles}
    UI-->>B: render app (token kept in session only)
    Note over UI: sidebar menu filtered by role<br/>admin sees Admin page
```

**Key wiring facts**

- **The browser never talks to the API directly in Docker mode** — the only
  published port a user needs is `8501`; `8000` is published for developers
  and Postman, but the product path is browser → ui → api.
- **JWT travels server-to-server** — the token is stored in Streamlit
  session state (per browser session), attached by `APIClient` on every
  call. The UI container holds no service credentials; the API's `SECRET_KEY`
  and the user's password never enter the UI's process beyond one login call.
- **Health check path** — the Home page's "Check API health" button hits
  `GET /health` through the same funnel, giving operators a one-click
  container-liveness probe from inside the UI.

---

### 7.3 — After P7-3 · Builder Wizard Traffic

The wizard adds ordinary CRUD traffic on the same hop — no new wiring:

| Wizard step | API call | Container hop |
|---|---|---|
| Select template | `GET /api/library/` | ui → api |
| Configure → Create | `POST /api/agents/` | ui → api |
| Deploy | `POST /api/agents/{id}/deploy` | ui → api |

All three are short, synchronous request/response calls — well inside the
`APIClient`'s 10-second timeout, and all finish inside one HTTP worker on
the API side. The wizard's step state lives in the **UI container's session
memory** (per browser), never on the server: the API remains stateless
(the Phase 2 rule holds — no sessions anywhere in-process).

---

### 7.4 — After P7-4 · Library Import/Export — a Container-Boundary Detail

Import and export are worth one infra note because they are the only Phase 7
flows where **bytes cross the container boundary as files**:

```mermaid
graph LR
    subgraph UIC ["agentforge-ui"]
        Box["JSON paste box<br/>validate_import_payload()"]
        DL["st.download_button<br/>template .json"]
    end
    subgraph APIC ["agentforge-api"]
        Imp["POST /api/library/import<br/>(validation is authoritative)"]
        Exp["GET /api/library/{id}/export"]
    end

    Box -->|"JSON in request body"| Imp
    Exp -->|"JSON response"| DL
```

- **Export**: the template JSON streams from the API's response body into a
  browser download handled entirely by Streamlit inside the UI container —
  no volume mounts, no shared filesystem between containers (there is none
  by design).
- **Import**: pasted JSON travels as a request body; the API re-validates
  everything (the UI's check is a UX courtesy). No container-side artefacts
  are created at any point.

---

### 7.5 — After P7-5 · Agent Management — the Polling Pattern

The first Phase 7 feature that generates **repeated traffic** from the UI.
The run itself executes asynchronously inside the `api` container (FastAPI
background task); the UI observes it by polling — a pattern that must stay
cheap, because every poll is a full container-to-container round trip:

```mermaid
sequenceDiagram
    participant B as Browser
    participant UI as agentforge-ui :8501
    participant API as agentforge-api :8000
    participant DB as agentforge-db :5432

    B->>UI: Run (input text)
    UI->>API: POST /api/agents/{id}/run
    API->>DB: write AgentLog (status=running)
    API-->>UI: 202 {run_id, status: running}
    UI-->>B: "running…" (page stays usable)
    loop poll_run — max 30 attempts, no sleeps
        UI->>API: GET /api/agents/{id}/runs/{run_id}/
        API->>DB: read AgentLog row
        API-->>UI: status (running → completed/failed)
    end
    UI-->>B: final output + logs
```

**Why this matters infrastructurally**

1. **Bounded polling protects both containers** — `poll_run` caps at
   `MAX_POLL_ATTEMPTS = 30` with no sleeps in code (deterministic tests);
   Streamlit's own rerun cadence paces the real-world loop, so the UI never
   hammers the API and the API never accumulates queued work per viewer.
2. **State lives only in the API's database** — the UI holds only
   `agents_active_run` (a run id) in session state. Kill the UI container
   mid-run and nothing is lost: the run continues in the API, and its result
   is in `agent_logs` — the UI is a window, never a store.
3. **The 202 keeps the HTTP layer honest** — no container ever holds an open
   connection waiting for an agent run; every hop is short-lived, so uvicorn
   workers in the API container stay free for other users.

---

### 7.6 — After P7-6 · Profile & Admin Panel

Two more endpoints on the same hop — `PUT /users/me` (profile edit) and
`GET /users` (admin list). The infra-relevant property is **where enforcement
lives**: the Admin page is hidden by role in the UI container's session, but
the actual gate is `AuthManager.require_admin()` inside the `api` container.
A non-admin who hand-crafts a request to `GET /users` on port 8000 receives a
403 from the API — the UI's menu is decoration; the network boundary is the
security.

```mermaid
graph LR
    subgraph UIC ["agentforge-ui"]
        PF["Profile page<br/>PUT /users/me"]
        AD["Admin page<br/>GET /users (role-gated menu)"]
    end
    subgraph APIC ["agentforge-api"]
        JWT["decode JWT + require_admin()"]
    end
    DB["agentforge-db"]

    PF --> JWT
    AD --> JWT
    JWT --> DB
    JWT -.->|"403 for non-admin — the real gate"| AD

    style JWT fill:#cce5ff
```
---

## Final Design — End of Phase 7

The three-tier service chain is fully live. The compose topology is
unchanged from Phase 5/6; what completed is the *traffic story*: every user
action now flows browser → ui → api, and the api is the only container with
database access and the only one with egress.

```mermaid
graph TB
    Browser["Browser (user)"]

    subgraph Host ["Published ports"]
        P8501["localhost:8501 → ui"]
        P8000["localhost:8000 → api (dev/Postman)"]
    end

    subgraph Net ["Docker Compose default bridge network"]
        subgraph UIC ["agentforge-ui — streamlit :8501"]
            App["app.py + pages\n(auth, builder, library,\nmanagement, profile/admin)"]
            Sess["session state\n(JWT + user + page — per browser)"]
            Client["APIClient — one funnel\n$API_BASE_URL=http://api:8000"]
        end
        subgraph APIC ["agentforge-api — uvicorn :8000"]
            Routers["routers · JWT · RBAC · 400-mapped"]
            BG["run endpoint → 202 +\nbackground task"]
            Exec["AgentExecutor + PHIMasker\n+ 11 skills (pinned)"]
        end
        subgraph DBC ["agentforge-db — postgres :5432"]
            Tables["6 tables (coded-text logs)"]
            Vol["pgdata volume"]
        end
    end

    OpenAI["OpenAI API (HTTPS :443)\nmasked text only — the ONLY egress"]

    Browser --> P8501 --> App
    Browser -.->|"dev only"| P8000
    App --> Sess
    App --> Client -->|"REST + Bearer (Docker DNS)"| Routers
    Routers --> BG --> Exec
    Routers --> Tables
    Tables --> Vol
    Exec --> OpenAI

    style UIC fill:#d4edda
    style Client fill:#cce5ff
    style APIC fill:#e2e3f5
```

**ASCII topology (end of Phase 7):**

```
┌────────────────────────────────────────────────────────────────┐
│  Docker Compose default bridge network (unchanged since P5)     │
│                                                                 │
│  ┌────────────────────┐  ┌───────────────┐  ┌───────────────┐  │
│  │ agentforge-ui      │  │ agentforge-api│  │ agentforge-db │  │
│  │ :8501 (Streamlit)  │─►│ :8000 (uvicorn)│◄►│ :5432         │  │
│  │                    │  │               │  │ (PostgreSQL)  │  │
│  │ ★ P7: real pages   │  │ routers+RBAC  │  │               │  │
│  │ auth/builder/lib/  │  │ 202+bg runs   │  │ 6 tables      │  │
│  │ mgmt/profile/admin │  │ Executor+PHI  │  │ PHI-free at   │  │
│  │ APIClient (1 funnel│  │ shield+skills │  │ rest ★ P6     │  │
│  │ → http://api:8000) │  │               │  │               │  │
│  │ session: JWT only  │  │               │  │               │  │
│  └────────────────────┘  └──────┬────────┘  └───────────────┘  │
│                                 │                              │
│  ★ = new/changed in Phase 7     │ HTTPS :443 — ONLY egress     │
│  (in-process; no topology       ▼                              │
│   change: no new containers,   ┌────────────────────────────┐  │
│   ports, volumes, env vars)    │ OpenAI API — masked text   │  │
│                                └────────────────────────────┘  │
└────────────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **Zero infrastructure deltas** — no compose service, port, volume or env
  var was added in Phase 7. The frontend is code inside an existing
  container; the topology diagram of Phase 5/6 is still literally correct.
- **A true three-tier chain** — browser → ui → api → (db, OpenAI). The UI
  container is now the platform's primary consumer; the API never knows a
  "frontend" exists (it sees ordinary authenticated REST clients).
- **Two published doors, one product path** — `8501` is the user's door;
  `8000` exists for developers/Postman and for the API's own health
  checks. `5432` remains a dev-only convenience, never needed by the UI.
- **The UI holds no secrets** — its config is one URL; credentials
  (`SECRET_KEY`, `OPENAI_API_KEY`, DB password) exist only on the `api`
  container via `env_file`/`environment`. The user's JWT passes through the
  UI per-session and nowhere else.
- **All UI→API traffic is short-lived HTTP** — including run monitoring,
  which polls bounded attempts instead of holding connections; the API's
  workers never block on agent execution.
- **The egress story is untouched** — Phase 7 added no outbound surface;
  the single HTTPS path to OpenAI (masked text, Phase 6) is the container
  network's only exit.

---

## What Phase 7 Enables (Infrastructure View)

```
Browser → ui :8501 → (Docker DNS) → api :8000 → postgres / OpenAI
              P7 all          P7-1 client     P5 topology    P4/P6 egress
```

The infrastructure story of Phase 7 is *role completion, not construction*:
the network was already shaped correctly, and the frontend simply began
using it — turning the compose stack from a single-app deployment into a
genuine three-tier service chain with clean trust boundaries at every hop
(session isolation in the UI, JWT+RBAC at the API, single-egress masking
on the way out). Phase 8 can now add audit/observability on the API side
without touching the UI at all, and Phase 9 can smoke-test the full
browser→ui→api→db flow against this exact topology.