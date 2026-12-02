# AgentForge Phase 2 — How It Works (Plain English)

> A simple guide to the Authentication & Authorisation layer built in Phase 2.
> Written for non-technical readers — no code required to understand it.

---

## What was built in Phase 2

Phase 2 gives AgentForge its **identity system**: users can create accounts, log in securely, manage their profile, and only access features they're allowed to see.

| Component | What it does |
|---|---|
| **User Registration** | Anyone can sign up with a username, email and password |
| **User Login** | Registered users log in and receive a secure "digital ticket" (token) |
| **Profile Management** | Users can view and update their own profile details |
| **Role-Based Access Control (RBAC)** | The system knows who is an admin and who is a regular user, and enforces it automatically |

---

## How it works (The Story)

Imagine a secure office building:

### 1. Registration → Moving in

When a new person wants to join, they fill out a registration form with:
- A **username** (their badge name)
- An **email** (how we contact them)
- A **password** (their personal secret)

The system checks:
- ✅ Is the username unique?
- ✅ Is the email valid and unused?
- ✅ Is the password strong enough (at least 8 characters)?

If everything checks out, they get their own user account and are assigned the **"user"** role by default.

### 2. Login → Getting a Security Badge

When the person arrives to work, they log in with their username and password. The system:
1. **Checks their password** (without ever storing the real password — it's encrypted)
2. **Issues a digital badge** called a JWT token — this is a small encrypted piece of data that proves who they are
3. **Gives them two badges**:
   - An **access token** (valid for 30 minutes) — like a day pass
   - A **refresh token** (valid for 7 days) — like a weekly pass to get new day passes

They carry this badge everywhere they go in the system. When they visit a protected page, they show their badge, and the system checks it instantly.

### 3. Viewing Your Profile → Checking Your ID Card

Any logged-in user can ask "Who am I?" by visiting `/users/me`. The system:
- Reads their badge
- Shows their name, email, roles, and account creation date
- **Never shows their password** (that would be a security breach!)

### 4. Updating Your Profile → Updating Your ID Card

If you want to change your name or email, you visit `/users/me` with your new details. The system:
- Checks your badge is valid
- Checks the new name/email isn't already taken by someone else
- Updates your record
- Confirms the change

### 5. Role-Based Access Control → Different Access Levels

Not everyone gets the same access. Our system has two roles:

| Role | What they can do |
|---|---|
| **Admin** | Full access — manage users, configure everything, see all agents |
| **User** | Standard access — create and manage their own agents, use the library |

When you try to access something, the system checks:
1. **Do you have a valid badge?** (Authentication) — If not, you're turned away (401 error)
2. **Are you allowed to see this?** (Authorization) — If you lack the right role, you're politely told "Access Denied" (403 error)

For example:
- ✅ An admin can view all users → **Access granted**
- ❌ A regular user tries to view all users → **403 Forbidden**
- ❌ Someone with an expired badge tries anything → **401 Unauthorized**

---

## Why this matters (Business Value)

| Feature | Why it matters |
|---|---|
| **Secure authentication** | Only real users can access the system — no anonymous access |
| **Token-based sessions** | Fast, scalable — no need to keep sessions on the server |
| **Role-based access** | Admins can manage the platform; regular users stay in their lane |
| **Profile management** | Users can keep their details up-to-date without admin help |
| **Password security** | Passwords are never stored in plain text — even we can't read them |

---

## Files Changed in Phase 2

| File | What's in it |
|---|---|
| `app/auth_manager.py` | The security brain — handles passwords, tokens, and role checks |
| `app/routers/auth.py` | Registration and login endpoints |
| `app/routers/users.py` | Profile read/update endpoints |
| `app/schemas/auth.py` | Data templates — defines what information goes in/out |
| `app/main.py` | Wires everything together |
| `tests/test_auth_endpoints.py` | Tests for registration and login |
| `tests/test_auth_manager.py` | Tests for password hashing and tokens |
| `tests/test_rbac.py` | Tests for role-based access control |
| `tests/test_profile.py` | Tests for profile management |

**Test coverage:** 71 tests, all passing ✅

---

## Key Security Principles

1. **Passwords are never stored** — they're encrypted using bcrypt (a one-way hash)
2. **Tokens are time-limited** — access tokens expire in 30 minutes; refresh tokens last 7 days
3. **Least privilege** — users get the "user" role by default; admins are explicitly assigned
4. **No data leakage** — passwords and internal details never appear in API responses
5. **Every action is checked** — every protected endpoint verifies both identity and permissions

---

## What comes next

Phase 2 is the **foundation of trust** for everything that follows. With authentication and authorization in place, the next phases can safely build:
- **Agent creation and management** (users only see their own agents)
- **Admin dashboard** (admins manage the whole platform)
- **Audit logging** (track who did what)
- **Enterprise features** (multi-team access, compliance reporting)

---

*Document version: 2026-12-01 | Phase 2 of AgentForge*