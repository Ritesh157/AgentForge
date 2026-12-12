# AgentForge — Interview QnA (Phase 8: Audit Trail, Reliability & Compliance)

> Covers all questions and answers about the work done in Phase 8 — the AuditLog service (P8-1), AgentLog hardening (P8-2), the health and readiness probes (P8-3), and DPDP Act 2025 compliance (P8-4).

---

## P8-1 · Audit Trail (AuditLog)

**Q: What is the audit trail and why was it needed?**

A: A permanent record of **human actions** — every login, registration, and agent create/update/delete/deploy/run — written automatically to an `audit_logs` table. Before Phase 8 the platform logged what *agents* did (`agent_logs`) but had no answer to an auditor's question: *"who did what, when?"* The audit trail answers exactly that, and because the system writes it (not the user), no one can quietly erase their own tracks through the product.

**Q: Why a separate `AuditLog` table instead of reusing `AgentLog`?**

A: They answer different questions. `AgentLog` is run history — rich payloads (input, output, status) per agent execution. `AuditLog` is a clean, compact record of *authorised actions* — who, what action, when. Merging them would compromise both shapes: run history would be full of non-run rows, and the audit trail would inherit content fields it must never carry. Two tables, two questions, neither compromised.

**Q: How does recording work?**

A: One funnel: `app/services/audit.py` exposes a single function, `record_audit(db, user_id, action, details)`. The routers call it after every mutating action succeeds — `user.register`, `user.login` in the auth router, and `agent.create`, `agent.update` (recording *which fields changed*), `agent.delete`, `agent.deploy`, `agent.run` in the agents router. Actions are dotted names so they're filterable; details are JSON carrying ids and names only.

**Q: What happens if the audit write itself fails?**

A: The system is **fail-open by design**: the failure is logged with a full traceback but never raised, and the user's request still succeeds. The reasoning: by the time we record it, the action has already succeeded — refusing legitimate work because a record-keeping write glitched punishes the wrong party. But it's never *silent*: the failure is always reported to operators via the log.

**Q: How do you keep PHI out of the audit trail?**

A: At the call site, with one rule: `details` never contains PHI, secrets, or free-text content. The sensitive case is `agent.run` — the audit entry stores only the **masked input** (`mask_result.masked_text` from Phase 6's PHI shield), never the raw text. The router is the one place that has the masked text in hand, which is exactly why the hook lives there.

**Q: Where is the audit hook placed — UI, model, or router?**

A: The **router**. Two reasons: first, every client (Streamlit UI, Postman, future apps) passing through the API is audited identically — the trail can't be bypassed by choosing a different door. Second, one funnel (`record_audit`) covers all actions, so the trail can't develop gaps by convention. The UI and the ORM models know nothing about auditing.

**Q: Why does the update action record changed fields instead of the values?**

A: `agent.update` stores `sorted(body.model_dump(exclude_unset=True).keys())` — the *list of fields that changed*, not their new values. That's enough for accountability ("who changed the temperature?") without dragging config content — potentially sensitive — into the audit table.

**Q: Can audit entries be edited or deleted?**

A: Not through any API — there is no update or delete endpoint for audit logs, by design. They're append-only from the product's perspective. (At the database level, of course, a DBA with direct access can do anything — that's an infrastructure permission question, not an application one.)

---

## P8-2 · AgentLog Hardening (No Phantom Runs)

**Q: What was the weakness in the run-logging before Phase 8?**

A: The run record is created *before* execution (Phase 4's rule — so failed runs are never lost), then updated when the agent finishes. But several failure paths could leave the row stuck at `running` **forever**: a setup/import error, a hung agent, or even a crash inside the error handler itself. A phantom "still running" is worse than a clean failure — for a hospital or bank it *hides the truth*.

**Q: What guarantee does Phase 8 establish?**

A: An absolute one: **every run ends in a terminal state — `completed`, `failed`, or `timeout`. A row is never left stuck at `running`.** This is now documented in the model's docstring and enforced by three layers of protection in the background task.

**Q: What are the three layers?**

A: 
1. **Setup failure caught** — executor import and config loading are wrapped in their own `try/except`; a startup error marks the row `failed` with the reason instead of dying silently.
2. **Thread-based timeout** — the run is submitted to a one-worker `ThreadPoolExecutor`; the task waits on `future.result(timeout=RUN_TIMEOUT_SECONDS)` (default 300s, configurable). A hung agent is cut loose and recorded as `timeout`.
3. **Last-resort write** — if even the outer handler blows up, a *fresh* DB session re-queries the row and forces it to `failed`. Even a crash inside the crash-handler can't strand the record.

**Q: Why a thread timeout instead of killing the process or using a queue?**

A: A thread pool gives a bounded wait without killing the server process — other requests keep flowing. And the project already decided: agent runs stay as FastAPI background tasks, and a queue (Celery/Redis) comes only when load demands it. A thread pool delivers the same *bounded-wait* guarantee with zero new infrastructure — two containers and a broker would have been overkill for the guarantee we needed.

**Q: Why is `timeout` a separate status from `failed`?**

A: They're different signals. A `failed` run is a *correctness* signal — the agent erred, the AI service rejected the call. A `timeout` is a *capacity/health* signal — the agent hangs, suggesting a stuck tool, an unresponsive endpoint, or resource exhaustion. Operators triage them differently, so the status vocabulary distinguishes them honestly.

**Q: Where does the timeout value come from?**

A: `RUN_TIMEOUT_SECONDS` in `app/config.py` (default 300), read through the existing pydantic-settings channel — so it's settable per environment via `.env` without a code change or image rebuild. Twelve-factor config.

**Q: Doesn't a hung thread keep running after the timeout?**

A: Honestly: `future.cancel()` releases the *wait*, and the row is recorded — but a thread blocked inside a socket read can continue in the background until it finishes or the process dies. That's the accepted trade-off of thread-based timeouts: we guarantee the **record is honest and bounded**, and the executor layer (HTTP timeouts on the OpenAI call) bounds the thread itself. A process supervisor or worker restart is the outer bound. This is a known, documented limitation of the in-process approach — and exactly the kind of thing a future queue-based worker would improve.

---

## P8-3 · Health & Readiness Probes

**Q: What two probes were added and what does each answer?**

A: Two different check-ups. `GET /health` is the **liveness** probe: *"is the process awake?"* — a trivial `200 OK` while the process runs. `GET /ready` is the **readiness** probe: *"can the system actually do its job?"* — it verifies dependencies (today: the database) and returns `200 ready` or `503 not_ready`.

**Q: Why does `/health` deliberately NOT check the database?**

A: Because of a trap. If the liveness probe also tested the database, a brief DB outage would make the orchestrator conclude *the program itself* is dead — and restart it. Now imagine the problem was never the program: you'd restart a perfectly healthy service, over and over, for someone else's outage. So liveness stays honest about its narrow job: dependency health lives *only* in readiness. The docstring states this rule in code.

**Q: How does the readiness check work?**

A: `_check_database()` opens a connection through the existing SQLAlchemy engine and runs a trivial `SELECT 1`. An `OperationalError` means the database is unreachable. The response is a per-check report — `{"status": "ready", "checks": {"database": "ok"}}` or `503` with `"unavailable"` — so an operator (or a load balancer) sees *exactly which* dependency failed, without parsing application logic.

**Q: Why 200/503 status codes instead of always-200 with a JSON body?**

A: Because probes are consumed by machines. Docker healthchecks, Kubernetes readiness probes and load balancers act on the status code directly — 503 means "hold traffic back" with zero interpretation. The JSON body is the human/debugging layer on top.

**Q: How is this used operationally?**

A: The orchestrator polls both around the clock: liveness failure → restart the container; readiness failure → stop sending traffic (but don't restart). The two-probe split is what prevents both classic failures — grounding healthy planes over a rainy sky, and boarding planes with a dead engine.

**Q: What changed about `/health` itself?**

A: Its behaviour is unchanged (always 200) — but it was previously just a hard-coded response with no defined contract. Phase 8 gave it an explicit role: the docstring now states it never touches dependencies, and `/ready` exists as the dependency-health surface. The semantics went from "a ping" to "a designed contract".

---

## P8-4 · DPDP Act 2025 Compliance

**Q: What is the DPDP Act and why build compliance now?**

A: India's **Digital Personal Data Protection Act 2025** governs how systems handle personal data. Most duties formally start 13 May 2027 — after our delivery. But retrofitting consent, deletion and breach machinery into a *live* system is the expensive, dangerous path. Phase 8 built the three core duties now: consent, retention/deletion, and 72-hour breach reporting. In healthcare and finance this isn't a feature — it's the price of entry.

**Q: How is consent managed?**

A: Consent is a first-class field on the `User` model — `consent` (boolean, default `False`) and `consent_given_at` (timestamp). Registration accepts a consent flag and stamps the time when granted (with a `user.consent.grant` audit entry through P8-1's funnel). Crucially, consent is **reversible**: `PUT /users/me` accepts a `ConsentUpdate`, so a user can grant or withdraw consent at any time. Profile responses expose the status. Consent is not a document in a drawer — it's a column the system checks.

**Q: What does the retention purge do?**

A: `purge_expired_data(db, retention_days)` deletes `agent_logs` rows strictly older than the cutoff — a row exactly at the boundary is kept — and returns the deleted count. It's exposed as an authenticated endpoint, `POST /compliance/retention-purge`, with an explicit `retention_days` argument (0 means purge everything). The default retention window is `DATA_RETENTION_DAYS` (365 days) in config.

**Q: Why is deletion an explicit endpoint instead of an automatic scheduled job?**

A: Deliberate: a purge is a *deliberate, auditable act*, not an invisible background sweeper. Explicit means: authenticated, parameterised, and returning a count — so deletion is intentional and traceable. When scheduled execution is wanted (production/Phase 9+), it can hang off the same router with no architecture change. Negative retention values are rejected with a warning, and the function fails open (returns 0, logs) rather than raising on DB errors.

**Q: How does the 72-hour breach clock work?**

A: The law requires personal-data breaches be reported to the regulator **within 72 hours of detection**. Phase 8 added a `BreachReport` model with a `report_deadline` field *baked in*: `breach_report_deadline(detected_at)` always returns `detected_at + 72 hours` — even for backdated detections, the deadline anchors to the original detection time, not to "now". Compliance isn't a person remembering a rule under pressure; the countdown is part of the record itself.

**Q: What does a breach report store — and what does it never store?**

A: A description, the affected data *types* (e.g. `["agent logs"]`), an estimated record **count**, status (`open`/`closed`), `detected_at`, the computed `report_deadline`, and on closure a resolution. It **never stores patient identifiers** — the same PHI rule as everywhere: a report *about* a breach must not itself leak data.

**Q: What's the breach lifecycle?**

A: A `/compliance` router (JWT-required, like every router): `POST /compliance/breaches` files an incident (deadline computed automatically), `GET /compliance/breaches` lists them, `GET /compliance/breaches/{id}` shows detail, and `POST /compliance/breaches/{id}/close` closes it with a resolution — recording `closed_at`. Open reports with approaching deadlines are what a compliance officer watches.

**Q: Is the breach actually *sent* to anyone yet?**

A: No — and we say so openly. `DPDP_BREACH_EMAIL` (the DPO notification address) is config scaffolding; actual notification to the data-protection authority is a documented follow-up. The *machinery* — the record, the deadline, the lifecycle — exists and is tested; the notification channel is the one deliberately unwired piece, so enabling it later is a deliberate, documented act (including as the platform's second egress).

**Q: What about edge cases in the compliance helpers?**

A: All tested: naive datetimes get UTC attached before the 72-hour math; a row exactly at the retention boundary is kept (strictly-older comparison); `retention_days = 0` purges everything; negative values are rejected; DB errors return 0 / None with a log instead of raising (fail-open, consistent with the audit service).

---

## Test Coverage

**Q: What tests were written for Phase 8?**

A: Four dedicated suites plus app tests, fully offline and deterministic:
- `tests/test_audit_log.py` (12) — audit row shape, every hook (register, login, agent create/update/delete/deploy/run), masked-input-only rule, fail-open behaviour on write failure.
- `tests/test_agent_log_hardening.py` (7) — terminal-status guarantee: setup failure → failed, hang → timeout, last-resort write; no path leaves a row at `running`.
- `tests/test_dpdp_compliance.py` (26) — deadline math (UTC normalisation, backdating, exact 72h), purge boundary semantics, breach lifecycle, consent grant/withdraw.
- `tests/test_app.py` — extended with probe tests: `/health` stays 200, `/ready` reports ready/unavailable per check with correct status codes.

**Q: How do you test "no phantom runs" without real hangs?**

A: Deterministically — the hardened worker is driven with fakes: a setup that raises (→ failed), an executor that blocks (→ the timeout path fires with a tiny configured timeout), and an outer exception (→ last-resort write). No sleeps beyond the timeout itself, no real agent, no network — the tests exercise the guarantee logic, not the wall clock.

**Q: What's the total test count after Phase 8?**

A: 707 tests passing across the whole platform.

---

## Design Trade-offs & Follow-ups

**Q: Why fail-open on audit writes? Isn't an unrecorded action a compliance risk?**

A: It's a considered trade-off. The alternative — failing the user's request when the *record* write fails — means a record-keeping glitch blocks legitimate, already-succeeded work. We chose: the action succeeds, the failure is logged loudly with a traceback so operators see it immediately. The audit trail is best-effort at the write layer but complete at the *action* layer — every hook is wired into every endpoint, so the only way to miss an entry is a write failure, which is never silent.

**Q: Thread-based timeout — why not `asyncio.wait_for` or a process kill?**

A: The executor's `run()` is synchronous (CrewAI/LangChain calls), so running it directly would block the event loop; wrapping in a thread is the standard bridge. `asyncio.wait_for` wouldn't actually stop a synchronous thread anyway — nothing in Python reliably kills a running thread. The honest design: bound the *wait*, record the outcome honestly, and bound the thread itself via the OpenAI client's own HTTP timeouts. A queue-based worker (Celery with soft time limits, or a process pool) is the documented upgrade path if harder guarantees are ever needed.

**Q: Why is `/ready` so simple — just one check?**

A: Because today the database is the only dependency whose failure changes what the service *can do*. The design is extensible, not fixed: the response is already a per-check dict, so adding an OpenAI reachability check or a disk check later means adding a key — the contract, the status codes and the orchestrator behaviour don't change. We built the shape, not just the one check.

**Q: Is storing a 72-hour deadline in the database enough for legal compliance?**

A: No — and we don't claim it is. The deadline-in-data solves the *tracking* duty honestly (no one has to remember the rule under pressure). Full compliance also needs the actual notification workflow, DPA registration, consent-language review and a privacy impact assessment — organisational work beyond code. What Phase 8 delivers is the *technical foundation* the compliance program sits on, built before the duties begin.

**Q: What did Phase 8 deliberately NOT build?**

A: Scheduled/automatic purges (the purge is an explicit authenticated act by design), breach *notification* to the regulator (`DPDP_BREACH_EMAIL` is unwired scaffolding), audit-log retention policies, and metrics dashboards (Prometheus-style). Each is a follow-up gated on an operational decision — none is an oversight.

**Q: What's the biggest design win of Phase 8?**

A: Capability without topology. The entire trust layer — audit funnel, guaranteed terminal run states, two probes, legal machinery — shipped as code inside the existing api container, with zero new containers, ports or volumes, and only three new environment variables. Every guarantee travels with the image, so scaling the API horizontally later inherits the whole trust layer for free — and the Phase 5 topology diagram remained literally correct throughout.

**Q: How does Phase 8 use what earlier phases built?**

A: It's a trust layer *on* the existing platform: audit entries reuse Phase 6's PHI mask (masked input in `agent.run` details); the run hook sits on Phase 4's 202-async design; compliance endpoints ride Phase 4's JWT/RBAC and Phase 2's middleware; the audit funnel records Phase 7 users' actions without the UI changing at all. Phase 9's planned smoke tests then prove these journeys end to end — that the trust layer works, not just exists.