# Phase 6 — Infrastructure Design Evolution

> Docker networking, component wiring and routing for Phase 6 (Domain Skills & Privacy Shield).  
> Each sub-task starts from the previous design and grows it. Mermaid diagrams show the container/component topology at each stage.

---

## Key Insight for Phase 6

Phase 6 added **no new containers and no new network routes**. Everything built in this phase lives *inside the existing API container*, as Python packages loaded at application start. That is a deliberate infrastructure decision:

- Skills and the PHI masker are **library code, not services** — they add no ports, no queues, no extra deployments.
- Keeping them in-process means the privacy rule ("mask before OpenAI sees data") is guaranteed by the *call graph*, not by network policy — there is no path around the masker.
- The `docker-compose.yml`, `Dockerfile` and routing table from Phase 5 are **unchanged**; only what happens *inside* the API process grew.

This document still traces the wiring per sub-task, because the **internal component wiring** (the call graph inside the API container) is what changed.

---

## Starting Point — Infrastructure at End of Phase 5

The deployment topology inherited by Phase 6:

```mermaid
graph TD
    subgraph Host
        subgraph Compose Network
            UI[ui :8501<br/>Streamlit] -->|REST http://api:8000| API[api :8000<br/>FastAPI/uvicorn]
            API -->|TCP 5432 postgres:5432| PG[(postgres :5432<br/>volume pgdata)]
        end
        DEV[Local dev<br/>uvicorn / streamlit] -.->|localhost:8000| API
        DEV -.->|localhost:5432| PG
    end
    API -->|HTTPS| OPENAI[OpenAI API<br/>external]

    style OPENAI stroke-dasharray: 5 5
```

Wiring facts:
- **Compose default network** connects all three services by service name (`api`, `postgres`, `ui`).
- Ports: `8501` (UI), `8000` (API), `5432` (Postgres) published to the host; internal traffic stays on the compose network.
- `DATABASE_URL` points at `postgres:5432` by service name; secrets via `.env` (`OPENAI_API_KEY`, `SECRET_KEY`).
- The single external egress is the API container → OpenAI.

**The gap:** inside the API, agent runs went `AgentExecutor → CrewAI → OpenAI` with an **empty tool registry** — no skills, and no protection on the OpenAI egress path.

---

## P6-1 · PHI Masking Pipeline

### Infra Before P6-1

The OpenAI egress was a direct line — nothing inspected the payload before it left the API container:

```mermaid
graph LR
    EX[AgentExecutor] --> CREW[CrewAI]
    CREW -->|raw user text| OPENAI[OpenAI API]
    style OPENAI fill:#ffcdd2
```

### Infra After P6-1

New package `app/phi_masking/` (pattern matcher) + `app/services/phi_masking.py` (the masker service). Still **in-process** — no container, no port. The executor's call graph gains a mandatory gate before and after the OpenAI boundary:

```mermaid
graph LR
    EX[AgentExecutor] --> M[🟢 PhiMaskingService<br/>mask]
    M -->|tokenised text only| CREW[CrewAI]
    CREW --> OPENAI[OpenAI API]
    OPENAI -->|answer| R[🟢 PhiMaskingService<br/>restore]
    R --> EX
    M -.->|mapping table<br/>in-memory only| MEM[(run memory)]

    style M fill:#c8e6c9
    style MEM stroke-dasharray: 5 5
```

**Wiring notes:**
- The masker is wired **inside the executor**, so every run — whatever the entry point (REST, background task, test) — passes through it. No route can bypass it.
- The mapping table is process memory for the duration of one run; it is **never** sent over any port and never written to the database or logs.
- No infra cost: zero new containers, zero new network rules. The privacy guarantee is enforced by the *shape of the call graph*.

---

## P6-2 · Finance Skills

### Infra Before / After P6-2

No topology change. What changed is the **registration wiring inside the API container** at application start:

```mermaid
graph TD
    subgraph API container startup
        MAIN[app/main.py lifespan] --> REG[register_finance_skills]
        REG --> TR[tool_registry<br/>global singleton]
    end
    subgraph At run time
        EX[AgentExecutor] -->|resolve names<br/>from AgentConfig.tools| TR
        TR --> F[🟢 finance skill instances<br/>portfolio_analysis · risk_assessment<br/>financial_reporting · market_research]
        F --> CREW[CrewAI crew]
    end

    style F fill:#c8e6c9
```

**Wiring notes:**
- `tool_registry` is a module-level singleton — one instance per API container process, filled during lifespan startup.
- Skills are resolved **per run**, from the agent's persisted `AgentConfig.tools` list — the registry is shared, the instances are not.
- Because registry and executor live in the same process, skill resolution is a plain function call: no service hop, no serialization.

---

## P6-3 · Healthcare Skills

### Infra Before / After P6-3

Topology unchanged; the same registration pattern is simply repeated for the second domain:

```mermaid
graph TD
    MAIN[app/main.py lifespan] --> RF[⚪ register_finance_skills]
    MAIN --> RH[🟢 register_healthcare_skills]
    RF --> TR[⚪ tool_registry]
    RH --> TR
    TR --> F[⚪ finance skills]
    TR --> H[🟢 healthcare skill classes<br/>clinical_summarization<br/>drug_interaction_check<br/>diagnostic_assist]

    style H fill:#c8e6c9
```

**Wiring notes:**
- Both domain modules follow one contract (`BaseSkill` → LangChain `BaseTool`), so the registry does not care which domain a skill belongs to.
- Healthcare skills consume **structured fields**; the P6-1 masker already handles those, so privacy and skills compose without any extra wiring.
- Infra lesson: **adding a domain must never touch the compose file, the Dockerfile or the router** — and it didn't.

---

## P6-4 · General Skills

### Infra Before / After P6-4

Same pattern, third domain — the skill library is now three-tier:

```mermaid
graph TD
    MAIN[app/main.py lifespan] --> RF[⚪ finance]
    MAIN --> RH[⚪ healthcare]
    MAIN --> RG[🟢 register_general_skills]
    RF & RH & RG --> TR[⚪ tool_registry]
    TR --> LIB[Skill library<br/>finance 4 · healthcare 3 · general 4<br/>🟢 document_qa · data_extraction<br/>report_generation · web_search]

    style LIB fill:#c8e6c9
```

**Wiring notes:**
- All three register-functions run in the lifespan hook before the API accepts traffic — the registry is never partially filled while serving.
- Registration is idempotent (same class = no-op), so restarts and test re-imports are safe — no startup race on the singleton.

---

## P6-5 · Skill Versioning

### Infra Before P6-5

Skills were addressed by **bare name** in a flat registry — a change to a skill changed every agent's behaviour silently, with no boundary to stop it:

```mermaid
graph LR
    DB[(AgentConfig.tools<br/>bare names)] --> EX[AgentExecutor]
    EX -->|name lookup| TR[⚪ tool_registry<br/>name → class]
    style TR stroke-dasharray: 5 5
```

### Infra After P6-5

A second in-process registry layer with **two wiring paths** — strict at the API boundary, lenient at run time:

```mermaid
graph TD
    subgraph Startup
        REGF[register_*_skills] -->|register| SR[🟢 SkillRegistry<br/>name → version → class]
        SR -.mirror.-> TR[⚪ tool_registry<br/>backward compatible]
    end

    subgraph Write path - HTTP
        RT[PUT/POST /api/agents] --> VAL[🟢 _validate_tool_pins]
        VAL -->|lookup| SR
        VAL -->|400 on bad pin| RT
        VAL -->|normalised pins| DB[(AgentConfig.tools<br/>name@version)]
    end

    subgraph Run path
        DB --> EX[AgentExecutor]
        EX -->|resolve pins| SR
        SR -->|pinned class| CREW[CrewAI crew]
    end

    style SR fill:#c8e6c9
```

**Wiring notes:**
- `skill_registry` is another module-level singleton in the same API process; `sync_to_tool_registry()` mirrors classes into the old registry so nothing downstream broke.
- The validation hook sits **in the router layer** — the HTTP boundary — so malformed pins are rejected before they ever reach the database. Routing is untouched: same endpoints, same ports, same container.
- The versioned registry is consulted twice per lifecycle: once at write (strict, raises 400) and once at run (lenient, skips unresolvable pins with a warning).

---

## Final Infrastructure Design — End of Phase 6

```mermaid
graph TD
    subgraph Host
        subgraph Compose Network
            UI[ui :8501<br/>Streamlit] -->|REST /api/*| API
            API -->|TCP 5432| PG[(postgres :5432<br/>pgdata)]
        end
    end

    subgraph API container - one process
        API[FastAPI app :8000]
        API --> RT[routers<br/>agents · auth · library · users]
        RT --> VAL[🟢 tool-pin validation]
        RT --> EX[AgentExecutor]
        subgraph In-process components
            SR[🟢 SkillRegistry]
            TR[⚪ tool_registry]
            PHI[🟢 PHI masker/restorer]
            SK[Skill library<br/>finance 4 · healthcare 3 · general 4]
        end
        VAL --> SR
        EX --> PHI --> CREW[CrewAI] --> SR
        SK -->|lifespan startup| SR -.mirror.-> TR
    end

    CREW -->|masked payload only| OPENAI[OpenAI API]

    style SR fill:#c8e6c9
    style PHI fill:#c8e6c9
    style OPENAI stroke-dasharray: 5 5
```

**The routing story in one line:** traffic enters only through `ui` → `api`, egresses only through `api` → OpenAI (masked) and `api` → Postgres; Phase 6's additions all live *inside* the API process, so the network topology, ports and compose file are identical to Phase 5.

---

## Key Infrastructure Principles (Phase 6)

1. **Library, not service.** Skills and the masker are in-process packages — zero new containers, ports, queues or compose entries; the deployment surface did not grow.
2. **Guarantees by call graph.** Privacy and validation are enforced inside the executor and the router — no network path can bypass them, so no firewall rule is needed to make them true.
3. **Startup-time wiring.** All registries fill during the lifespan hook, before the API serves traffic; registration is idempotent, so restarts are safe.
4. **Boundary validation.** The HTTP layer rejects bad pins with 400 before persistence; the run layer degrades gracefully — strict in, forgiving out.
5. **Backward-compatible evolution.** The new versioned registry mirrors into the Phase 3 registry — infrastructure extended without breaking any existing route or consumer.

## What Phase 6 Enables (Infrastructure View)

- **Same deployment, more capability:** the compose stack from Phase 5 runs 11 skills and a privacy pipeline without a single YAML change.
- **Audit-friendly topology:** one external egress (OpenAI), one egress to Postgres, all security-critical wiring inside one process — easy to review and to certify.
- **Ready for Phase 7:** the frontend can browse the skill catalogue and pinned versions over the existing REST routes; no new backend ports are required.