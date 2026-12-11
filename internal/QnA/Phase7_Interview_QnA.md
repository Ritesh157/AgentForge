# AgentForge — Interview QnA (Phase 7: Streamlit Frontend)

> Covers all questions and answers about the work done in Phase 7 — the UI scaffold (P7-1), login/register with role-aware navigation (P7-2), the Agent Builder wizard (P7-3), the Agent Library UI (P7-4), the Agent Management dashboard (P7-5), and the Profile/Admin panel (P7-6).

---

## P7-1 · UI Scaffold

**Q: What is the overall UI architecture and why was it built this way?**

A: A Streamlit web app split into four infrastructure modules and one module per page. `ui/app.py` is the entry point and page router; `ui/session.py` holds session state (token, user, page); `ui/api_client.py` is a single REST client wrapper (`APIClient`); `ui/navigation.py` is the role-aware page registry. Each page (`ui/pages/*.py`) splits further into **pure helper functions** (plain dicts in and out, no Streamlit imports) and **thin render functions**. This makes almost all UI logic unit-testable without the Streamlit runtime.

**Q: What is the hardest rule the frontend follows?**

A: The UI talks to the backend **REST only** — it never touches the database or CrewAI directly. The `ui/` package doesn't even import a database driver, so the rule is enforced by construction, not by discipline. Every capability reaches the user through the same authenticated API the developer used, so ownership checks, RBAC and validation stay in one place.

**Q: Why one API client instead of per-page HTTP calls?**

A: Because `APIClient` has a single request funnel (`_request()`): it attaches the `Authorization: Bearer` header automatically, applies a timeout, and translates HTTP statuses into typed exceptions — `AuthError` (401), `NotFoundError` (404), `ValidationError` (400/422), `ServerError` (5xx). It even flattens FastAPI's validation-error lists into readable sentences. Auth handling and error translation are defined once and cannot be forgotten by a page.

**Q: How do you test a frontend that normally needs a browser?**

A: Two layers. The pure helpers take plain dicts, so they're tested directly. The client is tested with `httpx.MockTransport` — a fake transport injected into `APIClient` — so tests exercise the real client code (headers, status mapping, body encoding) with zero network. And because the helpers avoid Streamlit imports, no Streamlit runtime is needed at all.

**Q: How does session state work, and why plain dicts?**

A: At runtime it's `st.session_state` — per-browser storage holding the JWT, the user profile, and the current page. But every helper in `ui/session.py` (`init_session_state`, `login`, `logout`, `has_role`, `get_client`) accepts any mapping, so the state layer is fully testable with ordinary dicts. The session stores only what the API returned — the UI is a viewer of server truth, never a second source of truth.

**Q: What is role-aware navigation?**

A: The page registry is a list of `(label, render, admin_only)` tuples. `visible_pages()` filters out admin-only pages unless the session user has the `admin` role, so a plain user never even sees the Admin menu entry. One important nuance we state openly: hiding the menu is **UX, not security** — the backend re-checks the role on every admin endpoint, so a hand-crafted request still gets a 403.

**Q: What happens if the selected page disappears (role change)?**

A: `render_navigation()` handles it explicitly: if the stored page isn't in the visible options, it falls back to Home. No crash, no blank screen.

**Q: Why does `app.py` insert the project root into `sys.path`?**

A: Because `streamlit run ui/app.py` puts `ui/` on the path, not the project root — so `import ui.*` would fail both locally and in Docker. One guarded insertion makes the package import work in every run mode.

---

## P7-2 · Login, Register & Role-Aware Navigation

**Q: How does the login flow work end to end?**

A: The login page validates credentials client-side, calls `POST /auth/login`, stores the returned JWT, then immediately calls `GET /users/me` to load the profile — and only commits token *and* profile to session state **after both succeed**. So there's no half-logged-in state: a failure mid-flow leaves the user logged out with a clear error.

**Q: Why validate client-side if the backend validates too?**

A: To save a round trip and give immediate, friendly feedback — username rules (3–50 chars, `^[a-zA-Z0-9_-]+$`), email format, password ≥ 8 characters mirror the backend Pydantic schemas exactly. But the mirroring is one-directional: the backend schema remains the **sole authority**; the client check is a courtesy that can never be the reason something is accepted.

**Q: What does the auth gate in `app.py` do?**

A: Before any navigation or page renders, `is_authenticated(state)` is checked. If there's no token, the login/register tabs render and `st.stop()` halts the script — the application body is unreachable without a session. This is again UX layering: the real gate is the JWT check on every API call.

**Q: Where does the password live?**

A: Only for the duration of the login call. Never stored in session state, never written anywhere. The session keeps the JWT and the profile dict only.

**Q: What roles exist and how does the UI use them?**

A: `admin` and `user`, carried in the profile's `roles` list. `has_role(state, "admin")` drives menu visibility (the Admin page) and small UI accents. Enforcement is always server-side — Phase 4's RBAC — the UI just doesn't invite users into doors that would 403 them.

---

## P7-3 · Agent Builder Wizard

**Q: What is the Builder and how is it structured?**

A: A four-step wizard — Select template → Configure → Preview → Deploy — for creating an agent with zero code. It's built as a **pure state machine**: an ordered `STEPS` list with `next_step()`, `previous_step()`, `set_step()` as pure functions, and the current step stored in session state. The render functions just read state and draw.

**Q: Why keep wizard state in the session instead of the backend?**

A: The backend must stay stateless (a hard project rule — no sessions in-process). The wizard is transient drafting state, so it belongs in the browser session; the API only ever sees the finished, validated payload. A refresh mid-wizard restores progress because the step and drafts live in session state.

**Q: How does the template step work?**

A: It fetches templates via `GET /api/library/`, presents them as "Name — category" options, and copies the template's config (`llm_params`, `tools`, `crewai_config`) as the starting point via `base_config_from_template()`. So the user begins from a proven configuration, not a blank page.

**Q: How are numeric inputs like temperature handled?**

A: Parse, don't coerce. `parse_temperature()` returns `(value, error)` — must be a float in 0.0–2.0, defaulting to 0.7 if blank; `parse_max_tokens()` must be a positive integer. Bad input is reported on the spot with a clear message; the UI never silently rounds or guesses what the user meant.

**Q: What validation runs before creating an agent?**

A: `validate_builder()` mirrors the backend's agent schema (name required and ≤ 200 chars, description ≤ 2000, temperature range, tools must be a list), and `build_agent_payload()` assembles the exact `POST /api/agents/` body. Again the backend re-validates — this is UX, not trust.

**Q: Why is Preview a separate step?**

A: Because creation is irreversible from the user's point of view. The preview renders the complete agent — config, tools, model — before anything is sent, so the user catches mistakes at reading speed instead of after a bad agent exists.

**Q: What happens on Deploy?**

A: Two separate calls: `POST /api/agents/` creates the agent as `draft`, then `POST /api/agents/{id}/deploy` marks it deployed. The UI mirrors the backend's draft→deployed lifecycle exactly — it cannot invent a lifecycle state — and afterwards hands the user to the Agents page.

---

## P7-4 · Agent Library UI

**Q: What can users do in the Library?**

A: Browse templates with category and official/community filters, search by keyword, read full details, import a template from pasted JSON, and export any template as a downloadable `.json` file — the portable "recipe" sharing mechanism.

**Q: How is filtering split between server and client?**

A: Category and official flags are sent to the API as query parameters (`GET /api/library/?category=...&is_official=...`) so the API stays authoritative over what exists. The text search is a pure client-side filter over the already-loaded list — case-insensitive match on name, description and id — because a round trip per keystroke would be slow and pointless.

**Q: How does template import work and what protects it?**

A: The user pastes JSON; `validate_import_payload()` checks it parses and carries `id` and `name`; then `POST /api/library/import` runs the backend's authoritative validation (id collisions, schema). Crucially, the imported template's provenance comes from the API: community templates are **displayed as community** — the UI has no power to upgrade provenance, so an import can never masquerade as official.

**Q: How does export work?**

A: `GET /api/library/{id}/export` returns the template JSON, and Streamlit's `st.download_button` delivers it as a `.json` file. Nothing is written to disk server-side; the file is generated in the browser from the API response.

**Q: How do the Library and Builder connect?**

A: Through one session key. Selecting a template in the Library stores `library_selected_template`; the Builder can open pre-loaded with it. The Library knows nothing about the Builder — shared state, not shared code, keeps the pages independent.

---

## P7-5 · Agent Management Dashboard

**Q: What does the Agents page offer?**

A: A searchable list of the user's agents; three tabs per agent — Overview (details plus deploy/archive/delete), Run (submit input, watch status), and Logs (full run history with status icons). Selection is kept in session state so reruns don't lose the user's place.

**Q: How does running an agent work, and why doesn't the page block?**

A: The Run tab calls `POST /api/agents/{id}/run`, which the API answers with **202 Accepted** — the run executes as a FastAPI background task. The UI then *polls*: `poll_run()` re-fetches `GET /runs/{run_id}/` up to `MAX_POLL_ATTEMPTS` (30) times until the status reaches `completed` or `failed`. No container ever holds an open connection waiting for an agent, so the page stays responsive and the API's workers stay free.

**Q: Why attempt-count polling instead of a timer or sleep loop?**

A: Determinism and honesty. Counting attempts (no `sleep`) keeps the tests offline and instant, while Streamlit's natural rerun cadence paces the real-world loop. If the budget runs out, the page shows the last known status instead of hanging — a bounded failure mode.

**Q: What happens if the user closes the page mid-run?**

A: Nothing is lost. Run state lives only in the API's database (`AgentLog`); the UI holds just a run id in session state. The run continues server-side and its result is waiting in the Logs tab when the user returns — the UI is a window, never a store.

**Q: What lifecycle actions exist and how do they map to the API?**

A: Deploy (`POST /deploy`, valid for drafts only), Archive (a soft delete — `PUT` with `status=archived`, reversible and non-destructive), and Delete (`DELETE`, permanent). The UI surfaces exactly the lifecycle the backend implements.

**Q: Whose agents can a user see?**

A: Only their own — and that's enforced by the backend, not the UI. Every list/detail/run call goes through JWT + ownership checks, so the API simply never returns another user's agents. The frontend couldn't widen that even with a bug.

**Q: Is anything sensitive visible in the logs?**

A: No. Logs display exactly what the API stores — and since Phase 6, `AgentLog` holds **coded (masked) text only**. The privacy guarantee is inherited from the executor, not re-implemented in the UI.

---

## P7-6 · Profile & Admin Panel

**Q: What can a user do on the Profile page?**

A: View their full profile (username, email, roles, id, member-since) and edit username and email. The edit form diffs the inputs against the current profile and sends **only changed fields** in `PUT /users/me` — matching the backend's partial-update contract. "Nothing changed" is caught client-side before any request.

**Q: How are profile updates validated?**

A: The same rules as registration (`validate_profile_update` mirrors the backend schema); blank fields mean "leave unchanged". On success the session's user object is refreshed in place, so the sidebar banner stays in sync. Conflicts — like a taken username — surface the API's message (409) verbatim.

**Q: What does the Admin panel do?**

A: It lists every registered user (`GET /users`) in a searchable dataframe filtering on username, email, id and roles. It's **read-only by design** — not a UI choice but a reflection of the API: the backend offers no user-edit or delete endpoints, so the panel cannot mutate users even if it wanted to.

**Q: What if a non-admin somehow reaches the Admin page?**

A: The API refuses. `fetch_users()` translates the 403 into a friendly "Admin access required." message — but the actual gate is `require_admin()` inside the API. Hiding the menu is UX; the backend's refusal is security.

**Q: Why did you add `update_me()` and `list_users()` to the client instead of raw calls?**

A: So both new endpoints ride the existing funnel — auth header, timeout and typed error translation for free. Adding a page never means adding HTTP plumbing.

---

## Test Coverage

**Q: What tests were written for Phase 7?**

A: Six dedicated suites — 185 new UI tests, fully offline:
- `tests/test_ui_scaffold.py` (35) — session helpers, navigation registry, role filtering, page fallback, `APIClient` funnel (headers, status→exception mapping, transport injection).
- `tests/test_ui_auth.py` (22) — client-side validation mirrors, atomic login commit, register-then-auto-login, error paths.
- `tests/test_ui_builder.py` (42) — step machine, template loading, temperature/max-tokens parsers, builder validation, payload assembly, preview, create+deploy sequence.
- `tests/test_ui_library.py` (30) — fetch with filters, pure search, categories, import payload validation, export.
- `tests/test_ui_management.py` (24) — agent list/search, status icons, run submission, bounded polling, deploy/archive/delete helpers, table/line formatters.
- `tests/test_ui_profile.py` (32) — new client methods, profile fetch, update validation/diffing, conflict surfacing, user search, admin 403 handling, display helpers.

**Q: How is the whole UI tested without a browser?**

A: The pure-helper/ thin-render split means almost all logic is plain functions tested directly; `httpx.MockTransport` fakes the network at the client layer; and Streamlit render functions are deliberately trivial enough that their logic lives in the tested helpers. No sleeps, no real API, no fixtures beyond in-memory dicts.

**Q: What's the total test count after Phase 7?**

A: 660 tests passing across the whole platform.

---

## Design Trade-offs & Follow-ups

**Q: Why Streamlit instead of a full SPA (React/Vue)?**

A: Fit for purpose. The product is an internal enterprise tool: forms, tables, and a wizard — not a pixel-perfect consumer experience. Streamlit ships in Python (one language, one deployable image, one test suite style), and the architecture we built — pure logic + thin render — means a future React frontend could reuse the entire API surface and business logic unchanged. The UI is disposable by design; the backend is the asset.

**Q: Why polling instead of WebSockets or server-sent events?**

A: The project already decided: agent runs are async with status in the DB, and a queue (Celery/Redis) comes only if load demands it. Polling matches that decision exactly — it needs no extra infrastructure, no sticky connections, and no protocol work. When a queue arrives, only `poll_run()`'s internals change; the page contract stays the same.

**Q: Is client-side validation ever a risk?**

A: Not as built, because it's strictly a superset-refinement: it can only reject earlier what the backend would reject anyway (the rules mirror the schemas), and every endpoint re-validates server-side. The dangerous direction — trusting the client — never happens; no endpoint accepts a value because the UI vouched for it.

**Q: What did Phase 7 deliberately NOT build?**

A: User management mutations (no API exists for them — the panel is honestly read-only), password changes, real-time collaboration, and mobile layouts. Each is a follow-up gated on a backend decision, not an oversight: the UI's scope always tracks the API's contract.

**Q: What's the biggest design win of Phase 7?**

A: The purity split. Because every page is pure helpers plus thin views, the *entire frontend logic layer* is covered by 185 offline tests in the project's existing pytest suite — an unusual property for UI code. Combined with the one-funnel API client, the frontend turned out to be as testable as the backend, which is what let Phase 7 ship six pages with near-zero infrastructure change and a green 660-test suite.

**Q: What does Phase 8 build on top of this?**

A: The audit trail and observability ride entirely on the API side — `AuditLog` records user actions and metrics expose system health — so the frontend needs no changes to benefit. The pages built here (dashboard, logs, admin panel) are the natural surfaces to display that data next.