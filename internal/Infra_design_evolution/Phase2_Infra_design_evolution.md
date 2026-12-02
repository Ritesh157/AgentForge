# Phase 2 — Infrastructure Design Evolution

> This document traces how the infrastructure evolved during Phase 2: request routing, dependency wiring between routers and services, token-based auth flows across containers, and inter-component communication. Each subtask shows the infra **before** and **after** with mermaid diagrams.

---

## P2-1 · AuthManager — Internal Service, No New Infra Layer

### Infra Before P2-1

At the end of Phase 1, the FastAPI container ran with only public endpoints and no auth infrastructure.

```mermaid
graph TB
    subgraph API["agentforge-api\n(FastAPI container)"]
        main["main.py\nGET /health\nGET /"]
        db["database.py\n→ PostgreSQL"]
        config["config.py\nSECRET_KEY (from .env)"]
    end

    subgraph PG["agentforge-db\n(postgres:16-alpine)"]
        tables["User table\n(no auth needed yet)"]
    end

    main --> db --> tables
    config -. "SECRET_KEY available but unused" .-> main

    style API fill:#d4edda
    style PG fill:#d1ecf1
```

### Infra After P2-1

A new `AuthManager` singleton is added to the API container. It reads `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES` and `REFRESH_TOKEN_EXPIRE_DAYS` from `.env` via `config.py`. No new containers or ports — this is pure in-process wiring.

```mermaid
graph TB
    subgraph API["agentforge-api\n(FastAPI container)"]
        env[".env\nSECRET_KEY\nACCESS_TOKEN_EXPIRE_MINUTES\nREFRESH_TOKEN_EXPIRE_DAYS"]
        config["config.py\n→ settings"]

        auth_manager["auth_manager.py\nAuthManager\nhash_password()\nverify_password()\ncreate_access_token()\ncreate_refresh_token()\ndecode_token()\noauth2_scheme"]

        bcrypt["bcrypt\n(password hashing)"]
        jose["python-jose\n(JWT encode/decode)"]
    end

    env --> config --> auth_manager
    auth_manager --> bcrypt
    auth_manager --> jose

    style auth_manager fill:#fff3cd
    style env fill:#f8d7da
```

**Key wiring:**
- `AuthManager` is a **singleton** — one instance shared across all routes via `auth_manager = AuthManager()`.
- `oauth2_scheme` is an `OAuth2PasswordBearer("/auth/login")` — it extracts the `Authorization: Bearer <token>` header from requests on protected routes.
- **No new HTTP endpoint** yet — the manager is called only from inside other route handlers.
- `SECRET_KEY` from `.env` must be **at least 32 random bytes** for JWT HS256; this is now a required secret (alongside `DATABASE_URL`).

### Environment Variable Impact

```mermaid
graph LR
    env[".env"]
    subgraph New_Entries["New required variables"]
        sk["SECRET_KEY"]
        expire["ACCESS_TOKEN_EXPIRE_MINUTES = 30"]
        refresh["REFRESH_TOKEN_EXPIRE_DAYS = 7"]
    end

    env --> sk
    env --> expire
    env --> refresh

    sk -. "used by"| AuthManager .-> jwt["JWT encode/decode"]
    expire -. "used by"| AuthManager .-> jwt
    refresh -. "used by"| AuthManager .-> jwt

    style New_Entries fill:#fff3cd
```

---

## P2-2 · POST /auth/register and POST /auth/login — First Authenticated Endpoints

### Infra Before P2-2

```mermaid
graph LR
    Client["HTTP Client"] --> API["FastAPI\nGET /health\nGET /"]
    API --> DB["PostgreSQL"]
```

### Infra After P2-2

Two new routes are registered via `auth_router`. The request flow now includes password hashing and JWT token generation — all happening **in-process** within the API container.

```mermaid
graph TB
    subgraph Client_Layer
        Browser["Browser / Postman / curl"]
    end

    subgraph API["agentforge-api\n(FastAPI container)"]
        subgraph Auth_Router["auth_router (prefix /auth)"]
            Register["POST /auth/register"]
            Login["POST /auth/login"]
        end

        AuthManager["auth_manager.py\nhash_password()\nverify_password()\ncreate_access_token()\ncreate_refresh_token()"]

        subgraph Schemas["schemas/auth.py"]
            RegReq["RegisterRequest\n(username, email, password)"]
            LogReq["LoginRequest\n(username, password)"]
            TokenResp["TokenResponse\n(access_token, refresh_token, token_type)"]
        end

        subgraph Middleware
            CORS["CORS Middleware"]
            ErrHandler["422 → 400 handler"]
        end
    end

    subgraph DB_Layer["agentforge-db\n(postgres:16-alpine)"]
        UserTable["User table\n(id, username, email,\npassword_hash, roles,\nis_active, created_at)"]
    end

    Browser --> CORS --> ErrHandler
    ErrHandler --> Auth_Router
    Auth_Router --> Register
    Auth_Router --> Login

    Register -->|"1. check uniqueness"| UserTable
    Register -->|"2. hash_password"| AuthManager
    Register -->|"3. INSERT"| UserTable

    Login -->|"1. SELECT by username"| UserTable
    Login -->|"2. verify_password"| AuthManager
    Login -->|"3. create tokens"| AuthManager
    AuthManager -->|"4. return TokenResponse"| Browser

    style Auth_Router fill:#d4edda
    style AuthManager fill:#fff3cd
    style UserTable fill:#d1ecf1
```

### Request Flow — Registration

```mermaid
sequenceDiagram
    participant C as Client (Browser/curl)
    participant MW as Middleware (CORS + 422→400)
    participant Reg as POST /auth/register
    participant AM as AuthManager
    participant DB as PostgreSQL

    C->>MW: POST /auth/register\n{username, email, password}
    MW->>Reg: Pydantic validation (RegisterRequest)
    Reg->>DB: SELECT WHERE username = ?
    DB-->>Reg: (empty — unique)
    Reg->>DB: SELECT WHERE email = ?
    DB-->>Reg: (empty — unique)
    Reg->>AM: hash_password(password)
    AM-->>Reg: bcrypt hash
    Reg->>DB: INSERT User(..., password_hash, roles=["user"])
    DB-->>Reg: row inserted
    Reg->>DB: refresh() → get generated fields
    DB-->>Reg: User row
    Reg-->>MW: 201 RegisterResponse
    MW-->>C: 201 Created (JSON)
```

### Request Flow — Login

```mermaid
sequenceDiagram
    participant C as Client
    participant MW as Middleware
    participant Log as POST /auth/login
    participant AM as AuthManager
    participant DB as PostgreSQL

    C->>MW: POST /auth/login\n(username, password)\nOAuth2 form
    MW->>Log: Pydantic validation (LoginRequest)
    Log->>DB: SELECT WHERE username = ?
    DB-->>Log: User row
    Log->>AM: verify_password(plain, hash)
    AM-->>Log: True
    Log->>AM: create_access_token(user_id)
    AM-->>Log: JWT (30 min)
    Log->>AM: create_refresh_token(user_id)
    AM-->>Log: JWT (7 days)
    Log-->>MW: 200 TokenResponse
    MW-->>C: 200 OK {access_token, refresh_token, token_type}
```

### Component Wiring — Router Registration

```mermaid
graph LR
    main["main.py\napp = FastAPI(...)"]
    auth_import["from .routers import auth_router"]
    include["app.include_router(auth_router)"]

    subgraph auth_module["app/routers/auth.py"]
        router_def["router = APIRouter(prefix='/auth', tags=['auth'])"]
    end

    main --> auth_import --> include
    auth_import -. "Python import" .-> router_def
    router_def -. "mounted at /auth" .-> include

    style router_def fill:#d4edda
    style include fill:#fff3cd
```

**Key wiring:**
- `main.py` does `from .routers import auth_router` then `app.include_router(auth_router)`.
- All auth endpoints are prefixed `/auth` via `APIRouter(prefix="/auth")`.
- `get_db` dependency (from `database.py`) is used by both endpoints for DB access.

---

## P2-3 · RBAC Middleware — Dependency Injection, No New Containers

### Infra Before P2-3

All routes are either public or have no role-based access control. A valid token is enough.

```mermaid
graph TB
    Request["Authenticated Request"]
    TokenCheck["Token valid?"]
    Request --> TokenCheck
    TokenCheck -->|"Yes"| Access["Access"]
    TokenCheck -->|"No"| Deny["401"]
```

### Infra After P2-3

Two new methods on `AuthManager` are wired as FastAPI **dependencies**. They can be used on any route via `Depends(auth_manager.require_admin)`.

```mermaid
graph TB
    subgraph FastAPI_Request_Pipeline
        Client["Client Request"]
        OAuth2["oauth2_scheme\n(extract Bearer token)"]
        subgraph RBAC_Layer["AuthManager — RBAC"]
            require_role["require_role(role, token, db)"]
            require_admin["require_admin(token, db)"]
        end
        Handler["Route Handler"]
    end

    subgraph DB["PostgreSQL"]
        UserTable["User table\n(id, roles, is_active)"]
    end

    Client --> OAuth2 --> require_role --> Handler
    require_role -->|"1. decode token"| require_role
    require_role -->|"2. load user"| UserTable
    require_role -->|"3. check roles"| require_role
    require_role -->|"✅ role match"| Handler
    require_role -->|"❌ no role"| Forbidden["403 Forbidden"]
    require_role -->|"❌ bad token / inactive"| Unauthorized["401 Unauthorized"]

    require_admin -. "delegates to"| "require_role('admin')" .-> require_role

    style RBAC_Layer fill:#fff3cd
    style Handler fill:#d4edda
```

### How RBAC Dependencies Wire Into Routes

```mermaid
graph TB
    subgraph Usage["Route-level wiring (no extra infra)"]
        PublicRoute["GET /health\n→ no Depends — public"]
        AuthRoute["GET /users/me\n→ Depends(oauth2_scheme)\n→ _load_user() in handler"]
        AdminRoute["GET /admin/something\n→ Depends(auth_manager.require_admin)\n→ returns User object to handler"]
    end

    subgraph AuthManager["AuthManager methods"]
        rr["require_role(role, token, db) → User"]
        ra["require_admin(token, db) → User"]
    end

    AdminRoute -->|"FastAPI injects dependency"| ra
    ra --> rr

    style AdminRoute fill:#f8d7da
    style AuthRoute fill:#d4edda
    style PublicRoute fill:#d1ecf1
```

**Key wiring:**
- **No new container, port or external service.** RBAC is purely in-process dependency injection.
- `require_admin` returns a `User` object — the handler receives it as a parameter and can access `user.id`, `user.username`, etc.
- The DB dependency (`Session`) is injected by FastAPI alongside the token.

### Error Routing Matrix — RBAC

| Error Code | Trigger | Where |
|---|---|---|
| 401 | Bad/expired JWT token | `require_role()` — decode step |
| 401 | User not found in DB | `require_role()` — load step |
| 401 | User inactive (`is_active=False`) | `require_role()` — active check |
| 403 | User lacks required role | `require_role()` — role check |

---

## P2-4 · GET /users/me and PUT /users/me — Second Router, Profile Layer

### Infra Before P2-4

Only `auth_router` is registered. All routes live under `/auth`.

```mermaid
graph LR
    main["main.py"] --> auth_router["auth_router\n/auth/register\n/auth/login"]
```

### Infra After P2-4

A second router (`users_router`) is registered with prefix `/users`. Protected routes now use `oauth2_scheme` + `_load_user()` for authentication.

```mermaid
graph TB
    subgraph API["agentforge-api\n(FastAPI container)"]
        main["main.py"]

        subgraph Auth_Router["auth_router (prefix /auth)"]
            Register["POST /auth/register"]
            Login["POST /auth/login"]
        end

        subgraph Users_Router["users_router (prefix /users)"]
            GetMe["GET /users/me"]
            PutMe["PUT /users/me"]
        end

        subgraph AuthManager["auth_manager.py"]
            decode["decode_token()"]
            oauth2["oauth2_scheme"]
        end

        subgraph Helpers["users.py — internal"]
            load_user["_load_user(db, token)"]
            to_response["_user_to_response(user)"]
        end
    end

    subgraph DB["PostgreSQL"]
        UserTable["User table"]
    end

    main --> Auth_Router
    main --> Users_Router

    GetMe --> oauth2 --> decode --> load_user --> UserTable
    GetMe --> to_response --> GetMe

    PutMe --> oauth2 --> decode --> load_user --> UserTable
    PutMe -->|"check uniqueness"| UserTable
    PutMe -->|"UPDATE"| UserTable
    PutMe --> to_response --> PutMe

    style Users_Router fill:#d4edda
    style Helpers fill:#fff3cd
    style AuthManager fill:#cce5ff
```

### Router Registration Wiring

```mermaid
graph LR
    subgraph main_py["app/main.py"]
        import_auth["from .routers import auth_router"]
        import_users["from .routers.users import\n  router as users_router"]
        include_auth["app.include_router(auth_router)"]
        include_users["app.include_router(users_router)"]
    end

    subgraph auth_py["app/routers/auth.py"]
        ar["router = APIRouter\n(prefix='/auth', tags=['auth'])"]
    end

    subgraph users_py["app/routers/users.py"]
        ur["router = APIRouter\n(prefix='/users', tags=['users'])"]
    end

    import_auth --> ar
    import_users --> ur
    import_auth --> include_auth
    import_users --> include_users

    style import_users fill:#d4edda
    style ur fill:#d4edda
```

### Request Flow — GET /users/me

```mermaid
sequenceDiagram
    participant C as Client
    participant MW as Middleware (CORS)
    participant O2S as oauth2_scheme\n(extract Bearer)
    participant GetMe as GET /users/me
    participant AM as AuthManager
    participant DB as PostgreSQL

    C->>MW: GET /users/me\nAuthorization: Bearer <token>
    MW->>O2S: extract token from header
    O2S-->>GetMe: token string
    GetMe->>AM: decode_token(token)
    AM-->>GetMe: payload {sub: "user-id"}
    GetMe->>DB: SELECT WHERE id = "user-id"
    DB-->>GetMe: User row
    GetMe->>GetMe: check is_active
    GetMe->>GetMe: _user_to_response()
    GetMe-->>MW: 200 ProfileResponse
    MW-->>C: 200 OK (JSON — no password_hash)
```

### Request Flow — PUT /users/me

```mermaid
sequenceDiagram
    participant C as Client
    participant MW as Middleware
    participant O2S as oauth2_scheme
    participant PutMe as PUT /users/me
    participant AM as AuthManager
    participant DB as PostgreSQL

    C->>MW: PUT /users/me\n{username: "new_name"}\nAuthorization: Bearer <token>
    MW->>O2S: extract token
    O2S-->>PutMe: token string
    PutMe->>AM: decode_token(token)
    AM-->>PutMe: payload {sub: "user-id"}
    PutMe->>DB: SELECT WHERE id = "user-id"
    DB-->>PutMe: User row
    PutMe->>DB: SELECT WHERE username = "new_name"
    DB-->>PutMe: (empty — unique)
    PutMe->>DB: UPDATE User SET username = "new_name"
    PutMe->>DB: commit() + refresh()
    DB-->>PutMe: updated User row
    PutMe->>PutMe: _user_to_response()
    PutMe-->>MW: 200 ProfileResponse
    MW-->>C: 200 OK
```

### Protected Route — Uniqueness Check Flow

```mermaid
flowchart TD
    A["PUT /users/me received"] --> B["Decode token + load user"]
    B --> C{"New username\nprovided?"}
    C -->|No| E["Skip username check"]
    C -->|Yes| D{"Same as current?"}
    D -->|Yes| E
    D -->|No| F{"SELECT WHERE\nusername = new?"}
    F -->|Found + different ID| G["409 Conflict"]
    F -->|Not found| H["Update username"]
    E --> I{"New email\nprovided?"}
    H --> I
    I -->|No| J["Skip email check"]
    I -->|Yes| K{"Same as current?"}
    K -->|Yes| J
    K -->|No| L{"SELECT WHERE\nemail = new?"}
    L -->|Found + different ID| M["409 Conflict"]
    L -->|Not found| N["Update email"]
    J --> O["commit() + refresh()"]
    N --> O
    O --> P["200 ProfileResponse"]

    style G fill:#f8d7da
    style M fill:#f8d7da
    style P fill:#d4edda
```

---

## Phase 2 — Complete Infrastructure Stack (Final Design)

### Full Container Wiring — End of Phase 2

```mermaid
graph TB
    subgraph Host["Host Machine"]
        env[".env\nDATABASE_URL\nSECRET_KEY\nACCESS_TOKEN_EXPIRE_MINUTES\nREFRESH_TOKEN_EXPIRE_DAYS"]
        compose["docker-compose.yml"]
    end

    subgraph Docker_Network["Docker Bridge Network\n(agentforge_default)"]
        subgraph PG["agentforge-db\n(postgres:16-alpine)"]
            pg_port["port 5432"]
            pg_data["pgdata volume"]
            pg_env["POSTGRES_USER/D/DB/PASSWORD"]
        end

        subgraph API["agentforge-api\n(python:3.11-slim + FastAPI)"]
            api_port["port 8000"]
            api_env["env_file: .env"]

            subgraph Routers["FastAPI Routers"]
                Public["GET /health\nGET /"]
                AuthR["auth_router\nPOST /auth/register\nPOST /auth/login"]
                UsersR["users_router\nGET /users/me\nPUT /users/me"]
            end

            subgraph Services["In-Process Services"]
                AM["AuthManager\n(bcrypt + JWT + RBAC)"]
                DBConn["database.py\n(SQLAlchemy engine)"]
                Config["config.py\n(Settings from .env)"]
            end
        end

        subgraph UI["agentforge-ui\n(python:3.11-slim + Streamlit)"]
            ui_port["port 8501"]
            streamlit_cmd["streamlit run ui/app.py"]
        end
    end

    subgraph External
        Browser["Browser / CLI\n(host:8000, host:8501, host:5432)"]
    end

    env --> api_env
    api_env --> Config
    Config --> AM
    Config --> DBConn
    DBConn -->|"SQL via psycopg2\n(host=postgres)"| PG
    Routers --> AM
    Routers --> DBConn
    streamlit_cmd -->|"REST calls\n(host=api, port=8000)"| API
    Browser --> pg_port
    Browser --> api_port
    Browser --> ui_port

    style PG fill:#d1ecf1
    style API fill:#d4edda
    style UI fill:#cce5ff
    style env fill:#f8d7da
```

### Route Map — Complete URL to File Mapping

```mermaid
graph TB
    subgraph URL_to_File["Route → Source File Wiring"]
        h1["GET /          → app/main.py:root()"]
        h2["GET /health    → app/main.py:health_check()"]
        r1["POST /auth/register → app/routers/auth.py:register()"]
        r2["POST /auth/login   → app/routers/auth.py:login()"]
        r3["GET  /users/me     → app/routers/users.py:get_my_profile()"]
        r4["PUT  /users/me     → app/routers/users.py:update_my_profile()"]
    end

    subgraph Dependencies["Each route depends on"]
        am["AuthManager — hashing, tokens, RBAC"]
        db["get_db() — SQLAlchemy session"]
        config["settings — config values"]
        oauth2["oauth2_scheme — Bearer extraction"]
    end

    r1 --> am
    r1 --> db
    r2 --> am
    r2 --> db
    r3 --> oauth2
    r3 --> am
    r3 --> db
    r4 --> oauth2
    r4 --> am
    r4 --> db

    style URL_to_File fill:#f9f9f9,stroke:#333
    style Dependencies fill:#fff3cd
```

### Cross-Container Communication Map

```mermaid
graph TB
    Browser["Browser / CLI"]
    UI["agentforge-ui\n(Streamlit :8501)"]
    API["agentforge-api\n(FastAPI :8000)"]
    DB["agentforge-db\n(PostgreSQL :5432)"]

    Browser -->|"HTTP :8501"| UI
    Browser -->|"HTTP :8000"| API
    Browser -->|"TCP :5432"| DB

    UI -->|"REST http://api:8000"| API
    API -->|"SQL postgres:5432"| DB

    style Browser fill:#f9f9f9,stroke:#333
    style UI fill:#cce5ff
    style API fill:#d4edda
    style DB fill:#d1ecf1
```

### Docker Compose — Updated Service Dependencies

```mermaid
flowchart TD
    A["docker-compose up -d"] --> B["Create network: agentforge_default"]
    B --> C["Start pgdata volume"]
    C --> D["Start agentforge-db\npostgres:16-alpine on :5432"]
    D --> E{"DB healthy?"}
    E -->|No| D
    E -->|Yes| F["Build & start agentforge-api\nuvicorn on :8000"]

    subgraph API_Health["API startup (Phase 2 additions)"]
        F1["Load .env → config.py"]
        F2["Init AuthManager (SECRET_KEY)"]
        F3["Register auth_router"]
        F4["Register users_router"]
        F5["Create DB tables (dev mode)"]
    end

    F --> F1 --> F2 --> F3 --> F4 --> F5
    F5 --> G{"API healthy?"}
    G -->|No| F
    G -->|Yes| H["Build & start agentforge-ui\nstreamlit on :8501"]
    H --> I["All 3 services running\nAuth layer active"]

    style API_Health fill:#fff3cd,stroke:#856404
```

### Authentication Flow — End-to-End (All Containers)

```mermaid
sequenceDiagram
    participant Browser as Browser
    participant UI as Streamlit (:8501)
    participant API as FastAPI (:8000)
    participant AM as AuthManager (in-process)
    participant DB as PostgreSQL (:5432)

    Note over Browser,DB: Phase 1 — Public access (no auth)
    Browser->>UI: Open app
    UI->>API: GET /health
    API->>DB: SELECT 1
    DB-->>API: OK
    API-->>Browser: {"status":"ok"}

    Note over Browser,DB: Phase 2 — Register → Login → Profile
    Browser->>API: POST /auth/register\n{username, email, password}
    API->>AM: hash_password(password)
    AM-->>API: bcrypt hash
    API->>DB: INSERT User (hash, roles=["user"])
    DB-->>API: row created
    API-->>Browser: 201 + ProfileResponse

    Browser->>API: POST /auth/login\n{username, password}
    API->>DB: SELECT User WHERE username=?
    DB-->>API: User row
    API->>AM: verify_password(plain, hash)
    AM-->>API: True
    API->>AM: create_access_token(user_id)
    AM-->>API: JWT (30 min)
    API-->>Browser: 200 + TokenResponse

    Browser->>API: GET /users/me\nBearer: <access_token>
    API->>AM: decode_token(token)
    AM-->>API: {sub: "user-id"}
    API->>DB: SELECT User WHERE id=?
    DB-->>API: User row
    API-->>Browser: 200 + ProfileResponse

    Browser->>API: PUT /users/me\n{email: "new@email.com"}\nBearer: <access_token>
    API->>AM: decode_token(token)
    AM-->>API: {sub: "user-id"}
    API->>DB: SELECT User WHERE id=?
    DB-->>API: User row
    API->>DB: SELECT WHERE email="new@email.com"
    DB-->>API: (empty — unique)
    API->>DB: UPDATE User SET email=?
    API->>DB: commit()
    DB-->>API: Updated
    API-->>Browser: 200 + ProfileResponse
```

---

### Summary of Infra Changes in Phase 2

| Area | Phase 1 | Phase 2 |
|---|---|---|
| **Routes** | 2 public (`/`, `/health`) | 4 total (+ `/auth/*`, `/users/*`) |
| **Routers** | None (inline in `main.py`) | 2 routers (`auth_router`, `users_router`) |
| **Auth infra** | None | `AuthManager` singleton (bcrypt + JWT + RBAC) |
| **New env vars** | `DATABASE_URL`, `APP_ENV` | + `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS` |
| **New .env secrets** | 0 | 1 (`SECRET_KEY`) |
| **New containers** | 0 | 0 (all changes in-process) |
| **New ports** | 0 | 0 (existing port 8000) |
| **New volumes** | 0 | 0 |
| **New network connections** | 0 | 0 (existing API→DB link used) |
| **Token auth** | No | JWT Bearer on `/users/*` |

---

*Document version: 2026-12-01 | Phase 2 of AgentForge*
*Records infrastructure evolution: P2-1 → P2-2 → P2-3 → P2-4 → Final*