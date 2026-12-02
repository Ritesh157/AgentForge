# AgentForge — Phase 2 System Design Evolution

> **Phase 2 — Authentication & Authorisation Layer**
>
> Documents how the system design evolved **through each sub-task** of Phase 2.
> Start from the bare Phase 1 endpoint, add one layer at a time, and reach
> the final production-ready design at the end of Phase 2.

---

## Phase 2 — Authentication & Authorisation

### 2.1 — Initial Design (End of Phase 1 Baseline)

Before any authentication work, the application had only a public health-check endpoint and raw data models with no user-facing access.

**Mermaid — Design at End of Phase 1**

```mermaid
graph LR
    Client["Client (Browser / Postman)"]
    API["FastAPI Backend"]
    DB["PostgreSQL"]
    Logger["JSON Logger"]

    Client -->|"GET /health"| API
    API -->|"query"| DB
    API -->|"log"| Logger

    subgraph app [/]
        main["main.py"]
        config["config.py"]
        database["database.py"]
        models["models/*"]
        middleware["middleware.py"]
        logging_cfg["logging_config.py"]
    end
```

**Key characteristics**
- No authentication or authorisation at all
- All routes are public — anyone can call them
- User model exists in the database but has no API access

---

### 2.2 — After P2-1 · AuthManager (JWT + Password Hashing)

The first building block: a central `AuthManager` class that handles password hashing (bcrypt), JWT token creation and verification, and a decode helper. This module is **internal only** — it has no HTTP endpoints yet.

**Mermaid — Design After P2-1**

```mermaid
graph LR
    AuthManager["AuthManager"]
    Bcrypt["bcrypt (password hashing)"]
    JWT["python-jose (JWT tokens)"]
    Config["config.py (SECRET_KEY, expiry settings)"]

    AuthManager -->|"hash / verify"| Bcrypt
    AuthManager -->|"encode / decode"| JWT
    AuthManager -->|"reads"| Config

    subgraph AuthManager
        hash_pw["hash_password()"]
        verify_pw["verify_password()"]
        create_at["create_access_token()"]
        create_rt["create_refresh_token()"]
        decode["decode_token()"]
    end
```

**What changed**
- **Password hashing** — bcrypt with auto-generated salt; one-way (irreversible)
- **JWT creation** — access tokens (30 min) and refresh tokens (7 days)
- **JWT decoding** — validates signature and expiry, returns payload dict
- **Configuration** — reads `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS` from env

**New files / changes**
- `app/auth_manager.py` — **created** (AuthManager class, oauth2_scheme)
- `app/schemas/auth.py` — **created** (RegisterRequest, RegisterResponse, LoginRequest, TokenResponse)

---

### 2.3 — After P2-2 · POST /auth/register and POST /auth/login

Two new endpoints make authentication user-facing. Registration validates input, hashes the password, and inserts a new user. Login verifies the password and returns a token pair.

**Mermaid — Design After P2-2**

```mermaid
graph TB
    Client["Client"]

    subgraph API [FastAPI]
        Router["auth_router (prefix /auth)"]
        Register["POST /auth/register"]
        Login["POST /auth/login"]

        Register --> AuthManager
        Login --> AuthManager

        subgraph AuthManager["AuthManager"]
            hash["hash_password()"]
            verify["verify_password()"]
            create_at["create_access_token()"]
            create_rt["create_refresh_token()"]
            decode["decode_token()"]
        end

        Router --> Register
        Router --> Login
    end

    subgraph DB [PostgreSQL]
        User["User table"]
    end

    Client -->|"POST /auth/register\n{username, email, password}"| Register
    Register -->|"INSERT"| User

    Client -->|"POST /auth/login\n{username, password}"| Login
    Login -->|"SELECT by username"| User
    Login -->|"hash_password"| hash
    Login -->|"verify_password"| verify
    Login -->|"create tokens"| create_at
    Login -->|"create tokens"| create_rt

    Register --> hash
```

**What changed**
- **`POST /auth/register`** — validates email with regex, checks password strength (≥8 chars), ensures username and email uniqueness, hashes password with bcrypt, creates user with "user" role, returns 201 with public profile
- **`POST /auth/login`** — looks up user by username, verifies password, returns access + refresh tokens; uses `OAuth2PasswordRequestForm` for standard OAuth2 compatibility
- **`app/routers/auth.py`** — **created** (auth_router with both endpoints)
- **`app/main.py`** — registers `auth_router`

**Error responses**
| Scenario | HTTP Status |
|---|---|
| Invalid email format | 400 Bad Request |
| Password too weak | 400 Bad Request |
| Duplicate username/email | 409 Conflict |
| Wrong password | 401 Unauthorized |
| User not found | 401 Unauthorized |

---

### 2.4 — After P2-3 · RBAC Middleware (Role-Based Access Control)

Two new `AuthManager` methods (`require_role` and `require_admin`) can be used as FastAPI dependencies on any route. They decode the token, load the user from the database, check their roles, and raise 401 or 403 as appropriate.

**Mermaid — Design After P2-3**

```mermaid
graph TB
    Client["Client"]
    Request["Authenticated Request\n(Bearer token)"]

    subgraph AuthManager["AuthManager — RBAC Layer"]
        require_role["require_role(db, role, token)"]
        require_admin["require_admin(db, token)"]
        decode["decode_token()"]
    end

    subgraph DB [PostgreSQL]
        User["User table\n(id, roles, is_active)"]
    end

    Request -->|"1. decode token"| decode
    decode -->|"2. load user"| User
    User -->|"3. check roles"| require_role
    require_role -->|"4a. role match"| AccessGranted["✅ Access Granted"]
    require_role -->|"4b. no match"| Forbidden["❌ 403 Forbidden"]
    decode -->|"4c. bad token"| Unauthorized["❌ 401 Unauthorized"]
    User -->|"4d. inactive / not found"| Unauthorized

    require_admin -->|"delegates to"| require_role
```

**What changed**
- **`require_role(role, token, db)`** — decodes token, loads user, checks `user.has_role(role)`; raises 401 on bad/inactive token, 403 on wrong role
- **`require_admin(token, db)`** — shortcut for `require_role("admin", ...)`
- **Error codes match project conventions:** 401 = bad token / inactive, 403 = wrong role

**New test file**
- `tests/test_rbac.py` — 12 tests covering all role-check paths

**How it's used in routes**
```python
@router.get("/admin/dashboard")
def admin_dashboard(
    user: User = Depends(auth_manager.require_admin),
):
    # only admins reach this line
```

---

### 2.5 — After P2-4 · GET /users/me and PUT /users/me

Profile endpoints let authenticated users read their own details and update username or email. Both are protected (require a valid token), and updates enforce uniqueness to prevent collisions.

**Mermaid — Design After P2-4**

```mermaid
graph TB
    Client["Client\n(Bearer token)"]

    subgraph API [FastAPI]
        UsersRouter["users_router (prefix /users)"]

        GetMe["GET /users/me"]
        PutMe["PUT /users/me"]

        UsersRouter --> GetMe
        UsersRouter --> PutMe
    end

    subgraph Auth["Auth Layer"]
        decode["decode_token()"]
    end

    subgraph DB [PostgreSQL]
        User["User table"]
    end

    Client -->|"GET /users/me"| GetMe
    GetMe -->|"1. decode token"| decode
    decode -->|"2. load user"| User
    User -->|"3. return profile\n(id, username, email, roles, created_at)"| Client

    Client -->|"PUT /users/me\n{username?, email?}"| PutMe
    PutMe -->|"1. decode token"| decode
    decode -->|"2. load user"| User
    PutMe -->|"3. check uniqueness"| User
    PutMe -->|"4. update & commit"| User
    User -->|"5. return updated profile"| Client

    style GetMe fill:#d4edda
    style PutMe fill:#d4edda
```

**What changed**
- **`GET /users/me`** — returns the authenticated user's public profile (never exposes password_hash); 401 on bad token or inactive account
- **`PUT /users/me`** — partial update of username and/or email; checks uniqueness (409 if taken by another user); commits to database
- **`app/routers/users.py`** — **created** (users_router with both endpoints)
- **`app/schemas/auth.py`** — added `ProfileResponse` and `ProfileUpdateRequest` schemas
- **`app/main.py`** — registers `users_router`

**New test file**
- `tests/test_profile.py` — 18 tests covering success, bad tokens, inactive users, duplicate checks, edge cases

**Error responses**
| Scenario | HTTP Status |
|---|---|
| Invalid / expired token | 401 Unauthorized |
| User not found | 401 Unauthorized |
| Inactive account | 401 Unauthorized |
| Username already taken | 409 Conflict |
| Email already taken | 409 Conflict |

---

### 2.6 — Final Design (End of Phase 2)

All four sub-tasks merged. The system now has a complete authentication and authorisation layer: users can register, log in, manage their profile, and role-based access control is enforced on all protected routes.

**Mermaid — Final Phase 2 Architecture**

```mermaid
graph TB
    Client["Client\n(Browser / Postman)"]

    subgraph API [FastAPI Backend]
        Health["GET /health\n(public)"]
        Root["GET /\n(public)"]

        subgraph AuthRoutes["auth_router (/auth)"]
            Register["POST /auth/register"]
            Login["POST /auth/login"]
        end

        subgraph UserRoutes["users_router (/users)"]
            GetProfile["GET /users/me"]
            UpdateProfile["PUT /users/me"]
        end
    end

    subgraph AuthLayer["AuthManager"]
        Hash["bcrypt hashing"]
        JWT["JWT tokens"]
        RBAC["require_role /\nrequire_admin"]
    end

    subgraph DB [PostgreSQL]
        User["User\n(id, username, email,\npassword_hash, roles,\nis_active)"]
    end

    Client --> Health
    Client --> Root

    Client -->|"no auth"| Register
    Register -->|"hash password"| Hash
    Register -->|"INSERT user"| User

    Client -->|"no auth"| Login
    Login -->|"verify password"| Hash
    Login -->|"create tokens"| JWT
    Login -->|"SELECT user"| User

    Client -->|"Bearer token"| GetProfile
    GetProfile -->|"decode + load"| RBAC
    RBAC --> User
    GetProfile --> Client

    Client -->|"Bearer token + body"| UpdateProfile
    UpdateProfile -->|"decode + load"| RBAC
    UpdateProfile -->|"check uniqueness"| User
    UpdateProfile -->|"UPDATE"| User
    UpdateProfile --> Client
```

**Component summary**

| Component | File | Responsibility |
|---|---|---|
| AuthManager | `app/auth_manager.py` | Password hashing, JWT creation/verification, RBAC |
| Auth Router | `app/routers/auth.py` | Registration and login endpoints |
| Users Router | `app/routers/users.py` | Profile read and update endpoints |
| Schemas | `app/schemas/auth.py` | Request/response models (Register, Login, Profile, Token) |
| Main App | `app/main.py` | Wires routers, middleware, lifespan |
| User Model | `app/models/user.py` | Database model with role management |

---

### 2.7 — End-to-End Flow Diagram

How a typical user session flows through the completed Phase 2 system:

```mermaid
sequenceDiagram
    participant C as Client
    participant A as FastAPI
    participant AM as AuthManager
    participant DB as PostgreSQL

    Note over C,DB: Registration
    C->>A: POST /auth/register
    A->>AM: hash_password(password)
    AM-->>A: password_hash
    A->>DB: INSERT User(username, email, password_hash, roles=['user'])
    DB-->>A: User created
    A-->>C: 201 Created + ProfileResponse

    Note over C,DB: Login
    C->>A: POST /auth/login (OAuth2 form)
    A->>DB: SELECT User WHERE username = ?
    DB-->>A: User row
    A->>AM: verify_password(plain, hash)
    AM-->>A: True
    A->>AM: create_access_token(user_id)
    AM-->>A: JWT access token
    A->>AM: create_refresh_token(user_id)
    AM-->>A: JWT refresh token
    A-->>C: 200 OK + TokenResponse

    Note over C,DB: Profile Read (Protected)
    C->>A: GET /users/me (Bearer token)
    A->>AM: decode_token(token)
    AM-->>A: payload {sub: user_id}
    A->>DB: SELECT User WHERE id = ?
    DB-->>A: User row
    A-->>C: 200 OK + ProfileResponse

    Note over C,DB: Profile Update (Protected)
    C->>A: PUT /users/me (Bearer + body)
    A->>AM: decode_token(token)
    AM-->>A: payload {sub: user_id}
    A->>DB: SELECT User WHERE id = ?
    DB-->>A: User row
    A->>DB: SELECT User WHERE username = ?
    DB-->>A: (empty — unique)
    A->>DB: UPDATE User SET username = ?
    DB-->>A: Updated
    A-->>C: 200 OK + ProfileResponse

    Note over C,DB: RBAC — Admin Only (Protected)
    C->>A: GET /admin/something (Bearer token)
    A->>AM: require_admin(token)
    AM->>DB: SELECT User WHERE id = ?
    DB-->>A: User row (roles=['user'])
    A->>AM: has_role('admin')?
    AM-->>A: False
    A-->>C: 403 Forbidden
```

---

### 2.8 — Error Handling Matrix

| Error Code | Trigger | Where it appears |
|---|---|---|
| **400** | Invalid email format, weak password | `POST /auth/register` |
| **401** | Bad/expired token, user not found, inactive account | All protected routes |
| **401** | Wrong password | `POST /auth/login` |
| **403** | Role required but user doesn't have it | Any route with `require_role` / `require_admin` |
| **409** | Duplicate username or email | `POST /auth/register`, `PUT /users/me` |
| **500** | Database error | Any route |

---

### 2.9 — Security Summary

| Principle | How it's enforced |
|---|---|
| **Passwords never stored in plain text** | bcrypt hashing with auto-generated salt |
| **Tokens are time-limited** | Access: 30 min, Refresh: 7 days |
| **Least privilege** | All users get `"user"` role; admin is explicit |
| **No data leakage** | Password hash never appears in any response |
| **Input validation** | Pydantic schemas reject bad data before it reaches the database |
| **Uniqueness enforced** | Username and email checked before register and profile update |

---

*Document version: 2026-12-01 | Phase 2 of AgentForge*
*Records design evolution: P2-1 → P2-2 → P2-3 → P2-4 → Final*