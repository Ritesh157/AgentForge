# Phase 2 — Interview Questions & Answers

> This document covers **all Phase 2 subtasks** with the kinds of interview questions a recruiter or technical interviewer might ask, along with model answers.
> Organised by component and then by difficulty (easy → hard → behavioural).

---

## General Project Questions

### Q: What was built in Phase 2?

**A:** Phase 2 added a complete authentication and authorisation layer to AgentForge:
1. **P2-1** — `AuthManager` class with password hashing (bcrypt), JWT token creation/verification (python-jose), and a global singleton instance.
2. **P2-2** — Two endpoints: `POST /auth/register` (create user with hashed password, uniqueness checks) and `POST /auth/login` (verify credentials, return access + refresh tokens).
3. **P2-3** — Role-Based Access Control (RBAC): `require_role()` and `require_admin()` methods that work as FastAPI dependency injections to protect admin-only routes.
4. **P2-4** — Profile endpoints: `GET /users/me` (read own profile) and `PUT /users/me` (update username/email with uniqueness enforcement).

### Q: Why did you build auth in phases instead of all at once?

**A:** Each subtask is independently testable and deployable. AuthManager (P2-1) is a pure module with no HTTP endpoints — it can be tested in isolation. Then P2-2 adds endpoints that call the manager. P2-3 adds middleware that any future route can use. P2-4 uses both P2-1 (token decoding) and P2-2 (login flow). This lets us test and ship incrementally, catch bugs early, and avoid a huge un-testable monolith.

---

## P2-1 · AuthManager

### Q: What is the AuthManager and what does it do?

**A:** `AuthManager` is a central class (singleton in `app/auth_manager.py`) that handles three jobs:
- **Password hashing** — uses `bcrypt` to hash passwords with auto-generated salt; one-way (irreversible).
- **JWT token management** — creates access tokens (30 min) and refresh tokens (7 days) using `python-jose` with HS256; also decodes/validates tokens.
- **RBAC** — `require_role()` and `require_admin()` that can be used as FastAPI dependencies.

### Q: Why bcrypt for password hashing?

**A:** bcrypt is specifically designed for password hashing:
- It's **slow by design** — the cost factor makes brute-force attacks expensive.
- It **auto-generates salt** for each hash — no two identical passwords produce the same hash.
- It's **adaptive** — the cost factor can be increased as hardware gets faster.
- It's widely audited and the industry standard.

### Q: How does the bcrypt hash look in the database?

**A:** It starts with `$2` (e.g. `$2b$12$...`) — the format encodes the algorithm, cost factor, salt and hash in one string. `bcrypt.checkpw()` parses all of that back out for verification.

### Q: What is JWT and why use it?

**A:** JSON Web Token (JWT) is a compact, URL-safe way to represent claims (facts) between parties. We use it because:
- **Stateless** — the server doesn't need sessions stored in memory or a session table.
- **Self-contained** — the token carries the user ID and expiry; the server just verifies the signature.
- **Lightweight** — sent in the `Authorization: Bearer <token>` header.

### Q: What algorithm do you use for JWT signing and why?

**A:** **HS256** (HMAC with SHA-256). It uses a shared secret key. Since we have a single backend and the tokens are short-lived (30 min), symmetric signing is fast and secure. RS256 (asymmetric) would be needed only if multiple services share public keys.

### Q: What's in the JWT payload?

**A:** The access token payload contains:
- `sub` — the user's UUID (subject claim)
- `exp` — Unix timestamp when the token expires
- `iat` — issued-at timestamp (set to `None` in our implementation, meaning the current time)

### Q: What's the difference between access token and refresh token?

**A:**
| | Access Token | Refresh Token |
|---|---|---|
| **Lifetime** | 30 minutes | 7 days |
| **Purpose** | Used for every authenticated API call | Used to get a new access token without re-entering password |
| **Claim** | `type: "access"` | `type: "refresh"` |

### Q: How does the secret key work?

**A:** `SECRET_KEY` is read from `.env` via `config.py` (pydantic-settings). It must be at least 32 random bytes for HS256. It's used to both sign and verify JWT tokens. If the key changes, all existing tokens become invalid.

### Q: Why is AuthManager a singleton?

**A:** It has no per-request state — it's just a collection of pure functions (hash, encode, decode). A single instance avoids re-creating the class on every request and lets all routers share it via `from app.auth_manager import auth_manager`.

### Q: What is `oauth2_scheme`?

**A:** It's an `OAuth2PasswordBearer("/auth/login")` instance. It's a FastAPI dependency that extracts the Bearer token from the `Authorization` header. Used on protected routes like `GET /users/me` and `PUT /users/me`.

### Q: What happens if SECRET_KEY is missing?

**A:** `config.py` uses pydantic-settings which will raise an error at startup if `SECRET_KEY` is not set in the environment, preventing the app from starting with a weak or missing key.

---

## P2-2 · POST /auth/register

### Q: What does the register endpoint do, step by step?

**A:**
1. Validates the request body (username 3-50 chars alphanumeric, valid email, password ≥8 chars) via Pydantic schema.
2. Checks if the username already exists in the database → 409 if taken.
3. Checks if the email already exists → 409 if taken.
4. Hashes the password with bcrypt.
5. Creates a new `User` row with UUID, username, email, password_hash, roles=["user"], is_active=True.
6. Commits to DB, refreshes to get generated values.
7. Returns 201 with the user's public profile (no password_hash).

### Q: Why does registration return the user's profile instead of just a message?

**A:** The UI needs the user's ID and email immediately after registration. Returning the profile avoids an extra API call. It also follows the REST principle of returning the created resource with 201.

### Q: Why is 201 Created used instead of 200 OK?

**A:** HTTP 201 is the correct status for POST that creates a new resource. It tells the client "your resource was created successfully." 200 would mean "the request was processed" without indicating creation.

### Q: What roles does a new user get?

**A:** Every new user gets `["user"]` by default. Admin role must be assigned separately (e.g. by a DB admin or future admin UI).

### Q: What password rules are enforced?

**A:** Minimum 8 characters, at least one uppercase letter and one digit. Enforced by Pydantic validators on `RegisterRequest`.

### Q: What are the username rules?

**A:** 3-50 characters, alphanumeric and underscore only. Enforced by regex `^[a-zA-Z0-9_]+$` in the Pydantic schema.

### Q: What happens if two users register at the same time with the same username?

**A:** At the application level, each request checks uniqueness before inserting. In a high-concurrency scenario, the database could enforce a `UNIQUE` constraint on the username column as an additional safety net (this is a future improvement).

### Q: Why does the response not include the password hash?

**A:** Security — the password hash should never leave the server. The response model (`RegisterResponse`) only includes `id`, `username`, `email`, `roles` and `created_at`.

### Q: How does uniqueness checking work?

**A:** Before inserting, we query `SELECT * FROM users WHERE username = ?` and `SELECT * FROM users WHERE email = ?`. If either returns a row, we raise 409 Conflict with a descriptive message.

---

## P2-2 · POST /auth/login

### Q: What does the login endpoint do, step by step?

**A:**
1. Accepts username and password (OAuth2 form-encoded body).
2. Looks up the user by username in the database.
3. If user not found, returns 401.
4. If user found, verifies the password against the bcrypt hash.
5. If password wrong, returns 401 with generic "Incorrect username or password" (don't reveal which part is wrong).
6. If password correct but account is inactive (`is_active=False`), returns 401 "User account is disabled".
7. If valid, creates an access token (30 min) and refresh token (7 days), returns 200 with both.

### Q: Why does the login error say "Incorrect username or password" instead of "User not found" or "Wrong password"?

**A:** Security best practice — revealing which part is wrong helps attackers enumerate valid usernames. A generic message forces them to guess both username and password.

### Q: Why does FastAPI use OAuth2PasswordRequestForm for login?

**A:** It follows the OAuth 2.0 Password Grant standard. This is the format that FastAPI's auto-generated Swagger UI expects — when you click "Authorize" in Swagger, it sends username/password as form-encoded data to `/auth/login`. It also makes our API compatible with OAuth2-aware clients.

### Q: What's in the token response?

**A:** `{"access_token": "...", "refresh_token": "...", "token_type": "bearer"}`. The client uses the access token in the `Authorization: Bearer <token>` header for subsequent requests.

### Q: What happens after the access token expires?

**A:** The client would use the refresh token (valid 7 days) to get a new access token without re-entering credentials. We planned a `/auth/refresh` endpoint for this (future work).

---

## P2-3 · RBAC (Role-Based Access Control)

### Q: How does role-based access control work in this app?

**A:** Two methods on `AuthManager` can be used as FastAPI dependencies:
- `require_role(db, role, token)` — decodes the JWT, loads the user from DB, checks `user.has_role(role)`, raises 401 on bad token or inactive, 403 on wrong role.
- `require_admin(db, token)` — shortcut for `require_role(db, "admin", token)`.

Usage: `Depends(auth_manager.require_admin)` on any route that needs admin access.

### Q: What is FastAPI dependency injection and why use it for auth?

**A:** FastAPI's `Depends()` lets you declare a function whose result is automatically computed before the route handler runs. If the dependency raises `HTTPException`, the route handler never executes — FastAPI short-circuits with the error response. This keeps auth logic out of every route handler and centralises it in `AuthManager`.

### Q: What is the difference between 401 and 403?

**A:**
- **401 Unauthorized** — the request is not authenticated (bad/missing/expired token, user not found, account inactive). The client should try to authenticate.
- **403 Forbidden** — the request is authenticated, but the user doesn't have permission for this resource. The client shouldn't retry with different credentials.

### Q: How does `has_role()` work on the User model?

**A:** `User` has a `roles` column that stores a Python list (PostgreSQL ARRAY). `has_role(role_name)` checks if `role_name` is in that list. A user can have multiple roles (e.g. `["user", "admin"]`).

### Q: What happens if a user has an empty roles list?

**A:** `has_role("admin")` returns `False`, so they get 403 Forbidden. Every user should have at least `["user"]` from registration.

### Q: Can you use RBAC on any route, not just admin routes?

**A:** Yes. `require_role()` accepts any role name. For example, you could protect an editor-only route with `Depends(auth_manager.require_role("editor"))`. The method is generic.

### Q: Why does require_role take db as a parameter?

**A:** It needs to load the user from the database to check their roles. The JWT only contains the user ID (`sub` claim); the roles are stored in the DB. FastAPI injects the DB session automatically.

### Q: What happens if the JWT is valid but the user was deleted from the database?

**A:** `require_role()` queries the DB and gets `None`, so it raises 401 "Could not validate credentials". This is correct — a deleted user shouldn't have access even with a valid token.

### Q: What happens if the JWT is expired?

**A:** `decode_token()` uses `JWT.decode()` with `algorithms=["HS256"]` and `options={"verify_exp": True}`. An expired token raises `ExpiredSignatureError`, which we catch and raise as HTTPException 401 "Token expired".

---

## P2-4 · Profile Endpoints

### Q: What do the profile endpoints do?

**A:**
- `GET /users/me` — returns the authenticated user's profile (id, username, email, roles, created_at). No password_hash.
- `PUT /users/me` — partial update of username and/or email. Enforces uniqueness. Returns updated profile.

### Q: Why is the prefix `/users` instead of `/auth`?

**A:** Different concerns: `/auth` handles authentication (register, login — no token needed). `/users` handles user-profile operations (token required). Separating them makes the API clearer and lets us add admin-only user routes (e.g. `GET /users` to list all) under the same prefix.

### Q: How is authentication enforced on these routes?

**A:** Both endpoints use `Depends(oauth2_scheme)` to extract the Bearer token, then call `_load_user()` which decodes the token, loads the user, and raises 401 on failure or inactive account.

### Q: How does PUT /users/me handle uniqueness?

**A:** If a new username is provided and differs from the current one, we check `SELECT WHERE username = ?`. If a different user has that name, return 409 Conflict. Same logic for email. If the user is updating to the same value they already have, it's a no-op (allowed).

### Q: Why use PUT instead of PATCH for profile updates?

**A:** Both are valid. We chose PUT because the endpoint represents updating the complete resource identity (username/email are core identity fields). PATCH would work too — the current implementation already supports partial updates (only send the fields you want to change).

### Q: What fields can be updated?

**A:** Currently `username` and `email`. Both are optional — you can update one, both, or neither (returns current profile). Password change is NOT on this endpoint (future work — needs old password confirmation).

### Q: Why is the response model `ProfileResponse` and not `User`?

**A:** `ProfileResponse` omits `password_hash` and `is_active` — these are internal fields that the user doesn't need in their profile. It follows the principle of least exposure.

### Q: What happens to the token when the username changes?

**A:** The JWT contains the user's **ID** (UUID) in the `sub` claim, not the username. So the token remains valid after a username change — `_load_user()` looks up by ID.

---

## Testing Questions

### Q: How many tests were written for Phase 2?

**A:** 48 total:
- `test_auth_manager.py` — 14 tests (password hashing, JWT creation/verification, decode, RBAC methods)
- `test_auth_endpoints.py` — 23 tests (schema validation, register endpoint, login endpoint)
- `test_rbac.py` — 12 tests (require_role, require_admin, all error paths)
- `test_profile.py` — 18 tests (GET /me, PUT /me, all success and error cases)
Total: 48 tests covering auth across 4 test files.

### Q: How do you test endpoints that need a database?

**A:** We use `MagicMock` to mock the `db` session. We set up the mock's `query().filter().first()` to return either `None` (unique) or a mock user object (duplicate). This avoids needing a real database in tests.

### Q: What does `@pytest.mark.anyio` do?

**A:** The register and login endpoints are `async def`, so they return coroutines. `@pytest.mark.anyio` tells pytest to await the coroutine. Without it, the test would compare a coroutine object to a dict and fail.

---

## Architecture & Design Questions

### Q: How does the overall request flow work?

**A:**
```
Client → CORS Middleware → 422→400 Handler → Router → Route Handler
                                                     → AuthManager (token decode)
                                                     → DB (user lookup)
                                                     → Response (Pydantic model)
```

### Q: How are routes registered in FastAPI?

**A:** Each router is a `APIRouter(prefix="...")` in its own file. `main.py` imports each router and calls `app.include_router(router)`. This keeps routes modular and testable in isolation.

### Q: What is the purpose of the 422→400 handler in middleware?

**A:** FastAPI returns 422 Unprocessable Entity for Pydantic validation errors. The LLD (Low-Level Design) specifies 400 Bad Request instead. The handler catches `HTTPException(status_code=422)` and re-raises as 400, keeping our API consistent with the design doc.

### Q: Why is FastAPI stateless?

**A:** No sessions or agent memory are stored in-process. Each request is self-contained: the token is decoded, the user is looked up from DB, and the response is sent. This means we can run multiple API containers behind a load balancer without shared state.

### Q: How does the DB dependency work?

**A:** `get_db()` in `database.py` is a generator that yields a `Session` and then closes it after the request. FastAPI calls it as a dependency, uses the session during the route, and cleans it up automatically.

### Q: What would happen if you deployed two API containers with different SECRET_KEY values?

**A:** Tokens issued by one container would fail verification on the other — `JWT.decode()` would raise `SignatureVerificationError` and return 401. That's why all API replicas must share the same `SECRET_KEY` (from a central secret manager).

---

## Security Questions

### Q: What security measures are in place?

**A:**
| Measure | How |
|---|---|
| Password hashing | bcrypt with auto-generated salt |
| Token expiry | Access: 30 min, Refresh: 7 days |
| No password in response | `RegisterResponse` and `ProfileResponse` omit `password_hash` |
| Role-based access | `require_role()` / `require_admin()` as route dependencies |
| Input validation | Pydantic schemas (email regex, password strength, username format) |
| Generic error messages | Login says "Incorrect username or password" — doesn't reveal which |
| HTTPS enforcement | CORS middleware + `.env` configuration for production |

### Q: Is bcrypt reversible?

**A:** No — bcrypt is a **one-way** hash. You can verify a password by hashing the input and comparing, but you can never extract the original password from the hash. This is why we use it instead of encryption.

### Q: What would you do about SQL injection?

**A:** SQLAlchemy uses parameterised queries — the `.filter(User.username == request.username)` builds a proper SQL query with bound parameters, never string interpolation. There's no raw SQL in our code.

### Q: What about CSRF protection?

**A:** JWT Bearer tokens in the `Authorization` header are not affected by CSRF (CSRF targets cookies). However, if we added session cookies in the future, we'd add CSRF tokens.

### Q: How do you handle secret rotation?

**A:** Currently `SECRET_KEY` is in `.env`. In production, it would come from a secret manager (AWS Secrets Manager, HashiCorp Vault). To rotate: generate a new key, deploy it, all old tokens become invalid (graceful forced logout).

---

## Deployment & DevOps Questions

### Q: How does this run in Docker?

**A:** `docker-compose.yml` starts three services:
- `agentforge-db` — PostgreSQL 16 with data volume
- `agentforge-api` — Python 3.11 with uvicorn, depends on db
- `agentforge-ui` — Streamlit on port 8501, depends on api

Phase 2 changes (auth, JWT) are all in-process within the API container — no new services needed.

### Q: What environment variables does Phase 2 add?

**A:** Three new variables from `.env`:
- `SECRET_KEY` — required for JWT signing (32+ random bytes)
- `ACCESS_TOKEN_EXPIRE_MINUTES` — defaults to 30
- `REFRESH_TOKEN_EXPIRE_DAYS` — defaults to 7

### Q: What would you add for production?

**A:**
- Database `UNIQUE` constraints on username and email (DB-level safety)
- Rate limiting on `/auth/login` (prevent brute-force)
- Token refresh endpoint (`POST /auth/refresh`)
- Password change endpoint
- Account deactivation endpoint
- Email verification on registration
- Account lockout after failed attempts
- CORS origin whitelist (not wildcard)

---

## Code Quality Questions

### Q: How many new files were created in Phase 2?

**A:** 3 new source files + 4 new test files:
- `app/auth_manager.py` — AuthManager class (257 lines)
- `app/schemas/auth.py` — Request/response schemas (88 lines)
- `app/routers/auth.py` — Register and login endpoints (102 lines)
- `app/routers/users.py` — Profile read/update endpoints (98 lines)
- `tests/test_auth_manager.py` — 14 tests
- `tests/test_auth_endpoints.py` — 23 tests
- `tests/test_rbac.py` — 12 tests
- `tests/test_profile.py` — 18 tests

### Q: Why put profile schemas in `schemas/auth.py` instead of a separate file?

**A:** Profile operations are tightly related to auth — they use the same JWT flow and operate on the same User model. Grouping them keeps the schema count low and makes imports easier. A separate file would add indirection for only 2 schemas.

### Q: How do you test async endpoints?

**A:** With `@pytest.mark.anyio`. The endpoint functions are `async def`, so calling them returns a coroutine. The anyio marker tells pytest to `await` it.

---

## Behavioural & Design Choices

### Q: Why python-jose instead of PyJWT?

**A:** `python-jose` supports multiple JWT claims and has a cleaner API for our use case (separate encode/decode with options). Both are fine — the important thing is that JWT verification is isolated in one place.

### Q: Why not use a framework like `fastapi-users` or `Auth0`?

**A:** This is an open-source project where understanding the auth layer is part of the learning. Building it ourselves gives us full control, no external dependencies, and makes it easier to customise (e.g. adding refresh tokens, custom claims). In production, we'd benchmark against Auth0 for enterprise features.

### Q: What was the hardest part of Phase 2?

**A:** Getting the RBAC dependency injection right — `require_role` needs both `db` and `token` injected by FastAPI, and the order matters. Also, making sure every error returns the correct HTTP status (401 vs 403) matched the project's error-handling conventions.

### Q: If you had more time, what would you add?

**A:**
- Token refresh endpoint (`POST /auth/refresh`)
- Password reset flow with email
- Email verification on registration
- Rate limiting on login (prevent brute-force)
- Audit logging for login/register events (using the `AuditLog` model)
- Admin user management (`GET /users`, `DELETE /users/{id}`)
- Multi-factor authentication

---

## Quick-Fire Questions

### Q: What HTTP method is used for registration?
**A:** POST

### Q: What HTTP method is used for login?
**A:** POST

### Q: What HTTP method is used for reading profile?
**A:** GET

### Q: What HTTP method is used for updating profile?
**A:** PUT

### Q: What status code does registration return on success?
**A:** 201 Created

### Q: What status code does login return on success?
**A:** 200 OK

### Q: What status code for duplicate username?
**A:** 409 Conflict

### Q: What status code for wrong password?
**A:** 401 Unauthorized

### Q: What status code for wrong role?
**A:** 403 Forbidden

### Q: What status code for expired token?
**A:** 401 Unauthorized

### Q: What hashing algorithm is used?
**A:** bcrypt

### Q: What JWT algorithm is used?
**A:** HS256

### Q: What's the access token expiry?
**A:** 30 minutes

### Q: What's the refresh token expiry?
**A:** 7 days

### Q: What claim stores the user ID in the JWT?
**A:** `sub`

### Q: What default role do new users get?
**A:** `["user"]`

### Q: Which dependency extracts the Bearer token?
**A:** `oauth2_scheme` (OAuth2PasswordBearer)

### Q: How is the password stored in the database?
**A:** As a bcrypt hash string (starts with `$2`)

### Q: Can the password hash be extracted from the JWT?
**A:** No — the JWT only contains `sub` (user ID), `exp` and `iat`.

---

*Document version: 2026-12-01 | Phase 2 of AgentForge*
*Covers: AuthManager, Register, Login, RBAC, Profile Read/Update*