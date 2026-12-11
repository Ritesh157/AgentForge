# AgentForge — Phase 7 System Design Evolution

> **Phase 7 — Streamlit Frontend**
>
> Documents how the system design evolved **through each sub-task** of Phase 7.
> Start from the Phase 6 platform (a complete, safe backend with no interface of
> its own) and grow a full **user-facing web application** — session state, a
> single REST messenger, login/register, the agent-builder wizard, the library
> storefront, the agent-management dashboard, and the profile/admin panel —
> reaching the final production-ready design at the end of Phase 7.

---

## Phase 7 — Streamlit Frontend

| Sub-task | Component | Responsibility |
|---|---|---|
| P7-1 | UI Scaffold | App shell, session state, REST client wrapper — the only door to the backend |
| P7-2 | Login / Register | Auth flow + role-aware navigation (admin-only pages hidden by role) |
| P7-3 | Agent Builder | Multi-step wizard: template → configure → preview → deploy |
| P7-4 | Agent Library | Browse, search, import and export templates |
| P7-5 | Agent Management | List agents, run them (async + polling), monitor status, view logs |
| P7-6 | Profile & Admin Panel | View/edit own profile; admin user-management panel |

---

## Starting Point — Design at End of Phase 6

Before Phase 7, the platform is complete but **faceless**: the backend can
authenticate users, serve templates, build agents, mask PHI and run crews —
all through REST APIs — but the only "client" is a developer with `curl` or
the OpenAPI docs page. There is no UI, no session, no login screen.

```mermaid
graph TB
    Dev["Developer / tester\n(curl, OpenAPI docs, pytest)"]

    subgraph API [FastAPI Backend — complete]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]
        LibRouter["library_router (/api/library)"]
    end

    subgraph Services ["Service Layer (Phase 3-6)"]
        Executor["AgentExecutor\n(+ PHI mask/restore)"]
        SkillReg["SkillRegistry + 11 skills"]
        Lib["AgentLibrary"]
    end

    DB["PostgreSQL"]
    OpenAI["OpenAI API"]

    Dev --> API
    API --> Services
    Services --> DB
    Executor --> OpenAI

    style Dev fill:#f8d7da
    style API fill:#d4edda
    style Services fill:#d4edda
```

**What's missing:** the red node. Every capability exists, but a hospital
manager or bank analyst cannot use any of it. Phase 7 builds the entire human
layer — under one hard rule established immediately in P7-1:

> **The UI talks REST only. It never touches the database or CrewAI.**

---

### 7.1 — After P7-1 · The Scaffold

**What was built**

- **`ui/app.py`** — **created**: Streamlit entry point. Adds the project root
  to `sys.path` (so `streamlit run ui/app.py` works locally and in Docker),
  initialises session state, and routes the selected page to a render
  function. Later sub-tasks only replace placeholders.
- **`ui/session.py`** — **created** with the session-state helpers:
  - `init_session_state(state)` — defaults `token`, `user`, `page`; keeps
    existing values (idempotent).
  - `login()` / `logout()` / `is_authenticated()` / `has_role()`.
  - `get_client(state)` — builds an `APIClient` pre-loaded with the stored
    token.
  - Every helper accepts **any plain dict**, so the whole state layer is unit
    testable without the Streamlit runtime.
- **`ui/api_client.py`** — **created** with class `APIClient`:
  - One `_request()` funnel: attaches `Authorization: Bearer <token>`
    automatically, maps status codes to typed exceptions (`AuthError` 401,
    `NotFoundError` 404, `ValidationError` 400/422, `ServerError` 5xx), and
    flattens FastAPI's validation-error lists into readable messages.
  - Base URL from `API_BASE_URL` env (default `localhost:8000`); transport is
    injectable → tests use `httpx.MockTransport`, never the network.
- **`ui/navigation.py`** — **created**: the page registry
  `PAGES = [(label, render, admin_only)]`, `visible_pages()` filters by role,
  and `render_navigation()` renders the sidebar and handles the "selected page
  vanished (role change) → fall back to Home" case.

**Key design decisions**

1. **One messenger, one funnel** — every HTTP call goes through a single
   `_request()` method. Auth headers, error translation and timeouts are
   defined once and cannot be forgotten by a page.
2. **The UI is a stateless viewer of server truth** — the session notebook
   holds only what the API returned (token, profile). The backend remains the
   only authority; the hard rule "Streamlit never touches the DB" is enforced
   by *construction* — no DB driver is even imported in `ui/`.
3. **Everything pure, rendering thin** — each page module splits into pure
   helper functions (dict in, dict out — no Streamlit imports) and thin render
   functions. The logic is fully testable offline.
4. **Role filtering happens in the registry**, not in pages — a page marked
   `admin_only` is invisible to non-admins; the menu entry is never even
   drawn.

```mermaid
graph TB
    subgraph UI [Streamlit Frontend — NEW]
        App["ui/app.py\n(entry point + page router)"]
        Nav["ui/navigation.py\n(PAGES registry,\nrole filtering)"]
        Sess["ui/session.py\n(token, user, page)"]
        Client["ui/api_client.py\n(APIClient — one funnel)"]
        Placeholder["Profile / Admin\n(placeholder pages)"]
    end

    subgraph API [FastAPI Backend — unchanged]
        Routers["auth / users /\nagents / library routers"]
    end

    App --> Nav --> Sess
    App --> Client
    App -.-> Placeholder
    Client -->|"HTTP + Bearer token only"| Routers

    style UI fill:#d4edda
    style Placeholder fill:#f8d7da
    style Client fill:#cce5ff
```

---

### 7.2 — After P7-2 · Login, Register & Role-Aware Navigation

**What was built**

- **`ui/pages/auth.py`** — **created**:
  - Client-side validation mirroring the backend schemas exactly
    (`validate_login`, `validate_register` — username 3–50 chars,
    `^[a-zA-Z0-9_-]+$`, email regex, password ≥ 8) so users see friendly
    errors *before* a round trip. The schemas remain the final authority —
    the client check only saves a trip.
  - `login_user()` — `POST /auth/login` → store token → immediately
    `GET /users/me` to load the profile → commit to session state only
    **after both succeed** (no half-logged-in state).
  - `register_user()` — validate → `POST /auth/register` → auto-login.
  - Login/register tabs render before any navigation; unauthenticated users
    never see the app body (`st.stop()` gate in `app.py`).

**Key design decisions**

1. **Session state commits atomically** — token and profile are written
   together only after both API calls succeed; a failure mid-flow leaves the
   user logged out, never half-authenticated.
2. **The password never persists** — only the JWT and the profile dict enter
   session state; the password exists for the duration of one call.
3. **Role-awareness is the registry's job (P7-1), exercised here** — the
   `admin_only` Admin page is now a real concern: `has_role(state, "admin")`
   decides visibility. Defense note: hiding the menu is UX, **not** security —
   the backend re-checks the role on every admin endpoint (Phase 4 RBAC), so
   a hand-crafted request still gets a 403.

```mermaid
graph LR
    subgraph Auth ["Login / Register (NEW)"]
        V["validate_*()\n(client-side mirror\nof backend schemas)"]
        L["login_user()"]
        R["register_user()"]
    end

    Gate["app.py auth gate\n(not logged in → st.stop)"]
    NavR["render_navigation()\nrole-aware menu"]

    subgraph API [FastAPI]
        Login["POST /auth/login"]
        Reg["POST /auth/register"]
        Me["GET /users/me"]
    end

    Sess["session: token + user\n(committed atomically)"]

    Gate --> V
    V --> L --> Login
    V --> R --> Reg
    L --> Me
    L --> Sess
    R --> L
    Sess --> NavR

    style Auth fill:#d4edda
    style Sess fill:#fff3cd
```
---

### 7.3 — After P7-3 · The Agent Builder Wizard

**What was built**

- **`ui/pages/builder.py`** — **created**: the four-step wizard
  (Select → Configure → Preview → Deploy):
  - **Step machine** — `next_step()` / `previous_step()` / `set_step()` are
    pure functions over an ordered `STEPS` list; the current step lives in
    session state, so refreshes and Back/Next never lose progress.
  - **Select** — loads templates (`fetch_templates` → `GET /api/library/`),
    shows them as labelled options (`Name — category`), and copies the
    template's config as the starting point (`base_config_from_template`).
  - **Configure** — name, description, domain and LLM params with strict
    parsers: `parse_temperature` (0.0–2.0, default 0.7) and `parse_max_tokens`
    (positive int) return `(value, error)` pairs — bad input is caught
    client-side with a clear message, never silently coerced.
    `validate_builder()` mirrors the backend's agent schema;
    `build_agent_payload()` assembles the exact `POST /api/agents/` body.
  - **Preview** — `preview_summary()` renders the complete agent (config,
    tools, model) *before* anything is created — no surprises.
  - **Deploy** — `create_agent()` then `deploy_agent()` (one click), then
    hands control back to the Agents page (`state["page"] = "Agents"` +
    rerun).

**Key design decisions**

1. **The wizard is pure state machine + thin views** — step transitions are
   pure functions tested without Streamlit; the render functions only read
   state and draw.
2. **Parse, don't coerce** — temperature and max tokens come back as
   `(value, error)`; the UI refuses to guess what the user meant.
3. **Create and deploy are separate calls** — the agent is created as
   `draft`, deployed only on explicit confirmation, mirroring the backend's
   draft→deployed lifecycle exactly (the UI cannot invent a lifecycle state).

```mermaid
graph LR
    subgraph Wizard ["Builder Wizard (NEW)"]
        S1["1 · Select\n(template + base config)"]
        S2["2 · Configure\n(name, domain,\nllm_params,\ntools)"]
        S3["3 · Preview\n(preview_summary)"]
        S4["4 · Deploy"]
        SM["step machine\n(next/previous/set — pure)"]
        SM --- S1 --- S2 --- S3 --- S4
    end

    subgraph API [FastAPI]
        List["GET /api/library/"]
        Create["POST /api/agents/"]
        Deploy["POST /api/agents/{id}/deploy"]
    end

    S1 --> List
    S4 --> Create --> Deploy
    Deploy -->|"page = Agents"| Mgmt["Agents page (P7-5)"]

    style Wizard fill:#d4edda
```

---

### 7.4 — After P7-4 · The Library Storefront

**What was built**

- **`ui/pages/library.py`** — **created** with two tabs (Browse / Import):
  - **Browse** — `fetch_templates(client, category, is_official)` (server-side
    filters passed as query params), `search_templates()` (pure,
    case-insensitive filter over name/description/id),
    `template_categories()` (sorted unique categories for the filter box),
    and `template_details_lines()` for the detail panel. Selecting a template
    stores `library_selected_template` so the Builder can open pre-loaded.
  - **Import** — a JSON paste box validated by `validate_import_payload()`
    (must parse, must carry `id`/`name`), then `POST /api/library/import`.
    The imported template is clearly marked **community** — the page shows
    the API's `is_official` flag and never overrides it.
  - **Export** — `GET /api/library/{id}/export` + `st.download_button`
    delivering the template as a `.json` file (portable recipe).

**Key design decisions**

1. **Filter server-side, refine client-side** — category/official filters go
   to the API as query parameters (the API stays authoritative); the text
   search is a pure client-side refinement of the already-loaded list (fast,
   no round trip per keystroke).
2. **Honest imports** — the import flow displays exactly what the API
   returned; a community template is labelled community. The UI has no power
   to upgrade provenance.
3. **Selection is shared state** — the library and the builder talk through
   one session key, so "browse → pick → build" is one continuous flow
   without the library knowing anything about the builder.

```mermaid
graph TB
    subgraph Library ["Library Page (NEW)"]
        Browse["Browse tab\nfetch + search +\ncategory filter"]
        Detail["Details panel\n(template_details_lines)"]
        Import["Import tab\nvalidate_import_payload\n+ POST import"]
        Export["Export\nGET /export →\ndownload .json"]
    end

    subgraph API [FastAPI]
        L1["GET /api/library/\n(?category, ?is_official)"]
        L2["POST /api/library/import"]
        L3["GET /api/library/{id}/export"]
    end

    Sess["session:\nlibrary_selected_template"]
    Builder["Builder page (P7-3)\nopens pre-loaded"]

    Browse --> L1
    Browse --> Detail
    Detail --> Export --> L3
    Import --> L2
    Detail --> Sess --> Builder

    style Library fill:#d4edda
```

---

### 7.5 — After P7-5 · The Agent Management Dashboard

**What was built**

- **`ui/pages/management.py`** — **created**: list → tabs (Overview / Run /
  Logs):
  - **List** — `fetch_agents()` + pure `search_agents()` (case-insensitive
    over name/description/domain/id); a selectbox keyed by
    `agents_selected` in session state preserves the choice across reruns.
  - **Overview** — `agent_details_lines()`, plus lifecycle actions:
    `deploy_agent()` (draft only), `archive_agent()` (soft-delete via
    `PUT status=archived`), `delete_agent()` (`DELETE`).
  - **Run** — `run_agent()` submits `POST /api/agents/{id}/run`; the API
    answers **202 asynchronously** with `status=running`. The page then calls
    `poll_run()`, which re-fetches `GET /runs/{run_id}/` up to
    `MAX_POLL_ATTEMPTS` (30) times until the run reaches `completed` or
    `failed` — with **no sleeps**, keeping tests deterministic.
  - **Logs** — `fetch_runs()` renders `runs_table_rows()` +
    `run_status_lines()`; status icons (🔄 / ✅ / ❌) make state legible at a
    glance. Input shown is exactly what the API returns — already masked by
    the Phase 6 shield.

**Key design decisions**

1. **Polling, not blocking** — the UI never waits inside a request; it
   re-fetches status. This matches the backend's async design (FastAPI
   background task, status in DB) and keeps the page responsive; a queue
   (Celery/Redis) can replace polling later without touching this code's
   shape.
2. **The budget, not a timer, bounds polling** — `poll_run` counts attempts,
   not seconds: deterministic for tests (no `sleep`), and returns the last
   known run if the budget runs out.
3. **Privacy is inherited, not re-implemented** — the dashboard shows logs
   as stored (coded text). Phase 6's masking means there is no PHI to leak,
   even if a future bug exposed the log store.

```mermaid
graph TB
    subgraph Mgmt ["Agents Page (NEW)"]
        List["list + search\n(fetch/search_agents)"]
        OV["Overview tab\ndeploy / archive / delete"]
        RUN["Run tab\nrun_agent (202 async)"]
        Poll["poll_run\n(max 30 attempts,\nno sleeps)"]
        Logs["Logs tab\nruns_table_rows"]
    end

    subgraph API [FastAPI]
        A1["GET /api/agents/"]
        A2["POST /{id}/run → 202"]
        A3["GET /{id}/runs/{run_id}/\n(status: running → completed)"]
        A4["GET /{id}/runs/"]
        A5["POST /deploy · PUT · DELETE"]
    end

    BG["Background task\n(AgentExecutor + PHI shield — Phase 6)"]
    DB["AgentLog\n(coded text only)"]

    List --> A1
    OV --> A5
    RUN --> A2 --> BG
    RUN --> Poll --> A3
    Logs --> A4
    BG --> DB
    DB --> A4

    style Mgmt fill:#d4edda
    style Poll fill:#cce5ff
```

---

### 7.6 — After P7-6 · Profile & Admin Panel

**What was built**

- **`ui/pages/profile.py`** — **created** with two pages:
  - **Profile** — `fetch_profile()` (`GET /users/me`) renders
    `profile_details_lines()`; an edit form sends **only changed fields**
    (`build_update_fields` → `PUT /users/me` via the new `update_me()`
    client method). `validate_profile_update()` mirrors the registration
    rules; blank fields mean "leave unchanged". On success the session's
    `user` is refreshed in place (sidebar and header stay in sync).
  - **Admin panel** — `fetch_users()` (`GET /users`, admin only) renders a
    searchable `st.dataframe` (`search_users` filters username/email/id/
    roles). A 403 is translated to "Admin access required." — but note the
    panel is read-only **because the backend offers no user-edit endpoint**;
    the UI could not mutate users even if it tried.
- **`ui/api_client.py`** — **extended**: `update_me()` and `list_users()`
  follow the P7-1 funnel (auth header + error translation for free).

**Key design decisions**

1. **Partial-update semantics in the UI** — the PUT body contains only
   changed fields, exactly matching the backend's partial-update contract;
   "nothing changed" is caught client-side before any request.
2. **Capability follows the API** — the admin panel's read-only nature and
   the profile's two-field scope are both *properties of the backend
   contract*, surfaced honestly rather than padded with controls the API
   cannot honour.
3. **403 is UX, not security** — the friendly message assumes the backend
   already refused the data; the real gate remains Phase 4 RBAC.

```mermaid
graph TB
    subgraph ProfileUI ["Profile Page (NEW)"]
        Show["GET /users/me\n(profile_details_lines)"]
        Edit["edit form\nvalidate → diff → PUT\n(update_me)"]
    end

    subgraph AdminUI ["Admin Panel (NEW — admin role only)"]
        Fetch["fetch_users\n(GET /users)"]
        Table["search + dataframe\n(read-only —\nno API to change users)"]
    end

    Sess["session user\nrefreshed on success"]
    RBAC["Backend RBAC\n(403 for non-admin — Phase 4)"]

    Show --> Edit --> Sess
    Fetch --> Table
    Fetch -.->|"403"| RBAC

    style ProfileUI fill:#d4edda
    style AdminUI fill:#d4edda
```
---

## Final Design — End of Phase 7

The complete system: a role-aware Streamlit frontend over the same REST API
the developer used in Phase 6 — with the hard rule intact at every layer.

```mermaid
graph TB
    User["User (browser)\ndoctor / analyst / manager"]

    subgraph UI [Streamlit Frontend — Phase 7]
        App["ui/app.py\n(entry + page router +\nauth gate)"]
        Nav["navigation.py\n(role-aware PAGES)"]
        Sess["session.py\n(token, user, page)"]
        Client["api_client.py\n(APIClient — one funnel,\nBearer token, typed errors)"]

        subgraph Pages ["Page Modules (pure helpers + thin renders)"]
            AuthP["auth\n(login / register)"]
            BuilderP["builder\n(4-step wizard)"]
            LibraryP["library\n(browse / import / export)"]
            MgmtP["management\n(list / run / poll / logs)"]
            ProfileP["profile\n(profile / admin panel)"]
        end
    end

    subgraph API [FastAPI Backend — Phases 2-6, unchanged]
        Routers["auth · users ·\nagents · library routers\n(JWT + RBAC, 400-mapped)"]
        Executor["AgentExecutor\n(PHI mask → crew → restore)"]
        Skills["SkillRegistry + 11 skills\n(version-pinned)"]
        Lib["AgentLibrary"]
    end

    DB["PostgreSQL\n(agents, configs, logs,\nusers — coded text only)"]
    OpenAI["OpenAI API\n(sees only masked text)"]

    User --> App
    App --> Nav
    App --> Sess
    App --> Pages
    Pages --> Client
    Client -->|"HTTP + Bearer token only\n(never the DB, never CrewAI)"| Routers
    Routers --> Executor --> Skills
    Routers --> Lib
    Executor --> DB
    Executor --> OpenAI

    style UI fill:#d4edda
    style Client fill:#cce5ff
    style API fill:#e2e3f5
```

**What each layer guarantees**

| Layer | Guarantees | Enforced by |
|---|---|---|
| Browser ↔ UI | Only this user's session sees their token/profile | Streamlit session isolation |
| UI ↔ API | Every request carries the Bearer token; errors are human-readable | `APIClient._request()` (one funnel) |
| API ↔ DB | Ownership, roles, validation on every endpoint | JWT + RBAC (Phase 4) — the UI hides nothing that matters |
| API ↔ OpenAI | No PHI ever leaves the building | PHI shield (Phase 6) — the UI never sees raw identifiers in logs |

---

## Key Architectural Principles (Phase 7)

1. **The Kitchen Is Off-Limits** — the UI imports no database driver and no
   CrewAI; it reaches capabilities only through the REST API. Replace or add
   a frontend later and the backend needs zero changes.
2. **One Funnel for All Traffic** — every HTTP call passes through
   `APIClient._request()`: auth header, timeouts and typed error translation
   are defined once and cannot be bypassed by a page.
3. **Pure Logic, Thin Views** — every page module splits into testable pure
   helpers (dict in → dict out) and Streamlit render functions; the entire UI
   logic layer is covered by offline tests (`tests/test_ui_*.py`,
   `httpx.MockTransport`, no network).
4. **Mirroring, Not Trusting** — client-side validation duplicates backend
   rules only to save round trips; the backend schema remains the sole
   authority. Hiding the Admin menu is UX; the backend's 403 is security.
5. **The Backend's Shape Is the UI's Shape** — partial PUTs, draft→deployed
   lifecycle, 202-async runs, community-vs-official provenance: the UI
   surfaces the API contract exactly, never inventing capabilities the API
   cannot honour.
6. **Responsive by Design** — agent runs are polled (bounded attempts, no
   sleeps) instead of blocked; long work happens behind the counter while
   the page stays usable.
7. **Privacy Is Inherited** — logs and run inputs shown in the UI are exactly
   what the API stores: already-masked text from Phase 6. The frontend adds
   no new exposure.

---

## What Phase 7 Enables

Before Phase 7, the platform was a complete but **faceless** engine — usable
only by developers. Phase 7 put a human front door on everything:

```
Login → Build (wizard) → Deploy → Run (async) → Monitor → Manage → Profile/Admin
  P7-2      P7-3          P7-3      P7-5         P7-5      P7-5      P7-6
```

Every non-technical user — a doctor, an analyst, a manager — can now walk the
full loop with a mouse, while every hard rule still holds: REST-only access,
RBAC enforced at the backend, and no raw PHI anywhere in the interface.

**What's next:** Phase 8 adds the audit trail and observability on top of
this frontend — who did what, when, and how healthy the system is — and
Phase 9 will smoke-test exactly the end-to-end flows this phase wired up.