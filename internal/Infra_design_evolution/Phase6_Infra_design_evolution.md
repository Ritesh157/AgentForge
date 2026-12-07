# Phase 6 — Infrastructure Design Evolution

> This document traces how the infrastructure evolved during Phase 6: the PHI
> masking pipeline, the eleven domain skills (finance, healthcare, general),
> the versioned skill registry, and the executor rewiring that puts all of it
> on the request path. Each subtask shows the infra **before** and **after**
> with mermaid diagrams covering Docker networking, component wiring, and
> request routing.
>
> **The headline:** Phase 6 added *no containers, no ports, and no network
> rules*. Everything is in-process growth inside the existing `api` container —
> but the request path through that container changed fundamentally, because
> the PHI shield now sits on the single egress path (API → OpenAI).

---

## Starting Point — Infrastructure at End of Phase 5

Three containers on one Docker bridge network. The `api` container serves all
routers in-process; the UI is REST-only; PostgreSQL is reachable only by
Docker DNS name. Inside the API container, `POST /api/agents/{id}/run` builds
a CrewAI crew and calls OpenAI — with **no de-identification step anywhere**,
and a tool list in `AgentConfig.tools` that resolves against a flat,
unversioned `tool_registry`.

```mermaid
graph TB
    subgraph Network["Docker Compose bridge network"]
        subgraph UI["Container: ui (agentforge-ui) — Streamlit :8501"]
            UIApp["ui/app.py — REST client only"]
        end

        subgraph API["Container: api (agentforge-api) — FastAPI :8000"]
            Routers["auth / users / agents / library routers"]
            Exec["AgentExecutor (CrewAI)\nruns on RAW input"]
            ToolReg["tool_registry\n(name → class, no versions)"]
            OpenAIC["OpenAIClient\n(rate limit + breaker)"]
            Lib["AgentForgeAgentLibrary\n(5 official + imported templates)"]
        end

        subgraph DB["Container: agentforge-db — PostgreSQL :5432"]
            Tables["6 tables incl. agent_templates"]
        end
    end

    OpenAI["OpenAI API (external HTTPS :443)"]

    UIApp -->|"http://api:8000 (Docker DNS)"| Routers
    Exec --> OpenAIC
    OpenAIC -->|"raw text — HARD RULE VIOLATION"| OpenAI
    Routers --> Tables
    Exec --> ToolReg
    Lib --> Tables

    style Exec fill:#f8d7da
    style OpenAIC fill:#f8d7da
```

**Gaps Phase 6 must close (infra view):**
- The **only egress path** — `api` → OpenAI on 443 — carries identifiable
  patient data. The project's hard rule says this must never happen.
- `AgentConfig.tools` entries are bare names with no version semantics, and
  there are no domain skills to resolve in the first place.
- No startup component registers domain capabilities; the lifespan hook only
  seeds templates (Phase 5).

---

## P6-1 · PHI Masking Pipeline

### Infra Before P6-1

A pure library module gap: no code, no container change. The privacy rule is
documented (CLAUDE.md) but unenforced.

```mermaid
graph LR
    Exec["AgentExecutor.run()"]
    OpenAI["OpenAI API"]
    Rule["Hard rule: 'mask patient identifiers\nbefore ANY OpenAI call'"]

    Exec -->|"raw text (no masking)"| OpenAI
    Rule -.->|"documented, not implemented"| Gap["❌ no masker class exists"]
```

### Infra After P6-1

`app/services/phi_masking.py` is created — a **stateless-by-convention,
deterministic, regex-based** masker. Infra facts worth noting:

- **Pure in-process library** — no I/O of any kind: no network call, no NLP
  service, no side-channel. The masker cannot become a new egress path or a
  new failure mode at the network layer.
- **The mapping is run-scoped memory** — the token→original dict lives only
  inside one `run()` call's stack. It is never written to PostgreSQL, never to
  a Docker volume, and never to stdout. Only the *count* of masked identifiers
  is logged (`logger.info` → JSON → Docker `json-file` driver), so even the
  log stream is PHI-free.
- **Testable without infrastructure** — because masking is deterministic
  regex, `tests/test_phi_masking.py` needs no OpenAI key, no database, and no
  network; it runs in every CI-like environment as-is.

```mermaid
graph TB
    subgraph API["Container: api (FastAPI process)"]
        subgraph Masker["app/services/phi_masking.py (NEW)"]
            PHIM["PHIMasker"]
            Patterns["Ordered regex patterns\nEMAIL→AADHAAR→ABHA→PAN→PHONE→MRN→NAME"]
            Token["Typed tokens [[TYPE_n]]"]
            Key["per-run mapping dict\n(stack memory only)"]
        end
        Exec["AgentExecutor.run()\n(P6-5 will wire this in)"]
        Log["JSON stdout logger\nlogs counts ONLY — never identifiers"]
    end

    Exec -.->|"will call before OpenAI"| PHIM
    PHIM --> Patterns --> Token
    PHIM --> Key
    PHIM --> Log

    style Masker fill:#d4edda
    style Key fill:#fff3cd
```

**Key wiring decisions after P6-1:**
- **No Docker surface change** — zero new containers, ports, volumes, or env
  vars. The masker ships inside the image (`COPY . .`).
- **Deterministic by design** — choosing regex over an NLP service or LLM
  prompt keeps the privacy path dependency-free: it can't be rate-limited,
  can't go down, and can't hallucinate a redaction.
- **Logging stays clean** — the app-wide JSON logging pipeline (Phase 1) is
  reused unchanged; the masker simply feeds it safe data.

---

## P6-2 · Finance Skills

### Infra After P6-2

`app/skills/base_skill.py` and `app/skills/finance.py` are created. Four
finance skills register into the **existing** Phase 3 `tool_registry` — the
same mechanism the executor already used for tools. This is the first subtask
where Phase 6 reuses a Phase 3 infrastructure decision instead of adding a
new one.

```mermaid
graph TB
    subgraph API["Container: api (FastAPI process)"]
        subgraph SkillLayer["app/skills/ (NEW package)"]
            Base["BaseSkill\n(extends AgentForgeBaseTool — Phase 3)"]
            Fin["finance.py:\nportfolio_analysis · risk_assessment\nfinancial_reporting · market_research"]
            RegFin["register_finance_skills()\n→ tool_registry (idempotent)"]
        end
        ToolReg["tool_registry (Phase 3 — reused)"]
        Exec["AgentExecutor\n(config['tools'] resolution)"]
    end

    Fin --> Base
    Fin --> RegFin --> ToolReg
    Exec -.->|"P6-5 wires resolution"| ToolReg

    style SkillLayer fill:#d4edda
    style ToolReg fill:#cce5ff
```

**Key wiring decisions after P6-2:**
- **Same registry, same process** — skills plug into `tool_registry` exactly
  like Phase 3 tools; no new service, no new module boundary at the container
  level. Skills are *content* for existing machinery.
- **No network capability in skill code** — the four skills make zero outbound
  calls, so the container's egress surface is unchanged (still only API →
  OpenAI). The single-egress-path property from Phase 4/5 holds.
- **Deterministic compute only** — the skills run CPU-bound pure functions in
  the FastAPI worker; no GPU, queue, or worker node is needed (consistent
  with the "background task for runs, nothing else" Phase 4 decision).

---

## P6-3 · Healthcare Skills

### Infra After P6-3

`app/skills/healthcare.py` adds three healthcare skills. The infra-relevant
new fact: the **masking module now has two consumers** (the executor will be
the third), making `phi_masking` a shared internal dependency rather than a
single-call-site utility. Healthcare skills also scrub their own *outputs*
via `_scrub_phi()`.

```mermaid
graph TB
    subgraph API["Container: api (FastAPI process)"]
        Health["app/skills/healthcare.py (NEW):\nclinical_summarization\n· drug_interaction_check\n· diagnostic_assist (+ disclaimer)"]
        Scrub["_scrub_phi() — output-side masking"]
        Base["BaseSkill._run\n(input-side masking — inherited)"]
        Masker["app/services/phi_masking.py\n(shared dependency, 2nd consumer)"]
        ToolReg["tool_registry"]
    end

    Base --> Masker
    Scrub --> Masker
    Health --> Base
    Health --> Scrub
    Health --> ToolReg

    style Health fill:#d4edda
    style Masker fill:#cce5ff
```

**Key wiring decisions after P6-3:**
- **Shared module, not a copy** — output scrubbing reuses `PHIMasker` rather
  than duplicating patterns; one implementation means one place to fix if a
  pattern changes.
- **Defence in depth as *layering*, not infrastructure** — the three masking
  layers (executor, skill input, healthcare output) are code-level layers
  inside one process; no inter-container isolation is claimed or needed,
  because no identifier ever needs to cross a boundary *after* masking.
- **Still no egress change** — healthcare skills are as offline as finance
  ones; synthetic-data-only test fixtures keep CI network-free.

---

## P6-4 · General Skills & Executor Wiring

### Infra Before P6-4

Eleven skills exist as classes, registered in `tool_registry`, but the
executor's run path still calls OpenAI on **raw input** and resolves tools
the old way. The privacy shield is built but not yet on the request path.

```mermaid
graph LR
    subgraph API["Container: api"]
        Exec["AgentExecutor.run()"]
        Raw["raw input_text"]
        Crew["CrewAI crew"]
        OpenAIC["OpenAIClient"]
        Reg["tool_registry"]
    end
    OpenAI["OpenAI API"]

    Exec --> Raw --> Crew --> OpenAIC --> OpenAI
    style Raw fill:#f8d7da
```

### Infra After P6-4

`app/skills/general.py` adds the four general skills, and — the important
infra event of the phase — **`AgentExecutor.run()` is rewired**: it now masks
`input_text` before the CrewAI call and restores tokens in the output
afterwards. The single egress path becomes PHI-free *by construction*.

```mermaid
graph TB
    subgraph API["Container: api (FastAPI :8000)"]
        subgraph RunPath["POST /api/agents/{id}/run — NEW internal path"]
            In["input_text (may contain PHI)"]
            Mask1["Layer 1: PHIMasker.mask()"]
            Masked["masked text only\nfrom here on"]
            Resolve["tool resolution\n(config['tools'])"]
            Crew["CrewAI crew\n(tools attached)"]
            Restore["PHIMasker.restore(output, mapping)\ntokens → real names"]
        end
        Gen["general.py (NEW):\ndocument_qa · data_extraction\nreport_generation · web_search"]
        RegFin2["register_finance_skills()"]
        RegHealth["register_healthcare_skills()"]
        RegGen["register_general_skills()"]
        Startup["main.py lifespan:\nregister_builtin_skills() — NEW step,\nruns BEFORE serving :8000"]
        ToolReg["tool_registry\n(11 skills + Phase 3 tools)"]
        OpenAIC["OpenAIClient (egress, :443)"]
    end
    OpenAI["OpenAI API\n(sees ONLY masked text)"]
    Log["AgentLog → PostgreSQL\n(coded text only — no PHI at rest)"]

    In --> Mask1 --> Masked --> Crew
    Resolve --> Crew
    Gen --> RegGen
    RegFin2 --> ToolReg
    RegHealth --> ToolReg
    RegGen --> ToolReg
    Resolve --> ToolReg
    Crew --> OpenAIC --> OpenAI
    Crew --> Restore
    Crew --> Log
    Startup -.-> RegFin2
    Startup -.-> RegHealth
    Startup -.-> RegGen

    style Mask1 fill:#d4edda
    style Restore fill:#d4edda
    style RunPath fill:#f0f8ff
```

**Key wiring decisions after P6-4:**
- **The privacy chokepoint is one function** — masking sits inside
  `AgentExecutor.run()`, the *only* code path that reaches OpenAI. Every run
  endpoint (sync and future queued) inherits protection without knowing it.
- **Startup registration order** — the lifespan hook now runs
  `setup_logging() → seed templates → register_builtin_skills() → serve`.
  Skills are guaranteed present before the first request, mirroring Phase 5's
  seed-before-serve guarantee; both registrations are idempotent, so restarts
  and multi-worker boots are safe.
- **Logs and DB never hold PHI** — `AgentLog` rows are written with the coded
  text, so the PostgreSQL container and its `pgdata` volume are PHI-free at
  rest; only the caller's HTTP response (after restore) contains real names.
- **`web_search` respects the egress rule** — it ranks *supplied* results;
  the container's outbound surface remains exactly one HTTPS destination.

---

## P6-5 · Versioned Skill Registry

### Infra Before P6-5

Tool resolution goes straight through the flat `tool_registry`: a name maps to
one class. Shipping a v2 of a skill would silently change behaviour for every
existing agent.

```mermaid
graph LR
    Cfg["AgentConfig.tools\n['drug_interaction_check']\n(no version)"]
    Exec["AgentExecutor"]
    Flat["tool_registry\n(name → single class)"]
    Risk["❌ skill update silently\nchanges every agent"]

    Cfg --> Exec --> Flat
    Flat --> Risk
```

### Infra After P6-5

`app/skills/registry.py` introduces `SkillRegistry` (global singleton
`skill_registry`), and the executor now resolves pins through it. This is a
**wiring change, not a topology change** — the registry is another
in-process singleton, exactly like `agent_library` (Phase 5) and
`tool_registry` (Phase 3).

```mermaid
graph TB
    subgraph API["Container: api (FastAPI process)"]
        subgraph PinFlow["Pin resolution chain (NEW wiring)"]
            Cfg["AgentConfig.tools\n['clinical_summarization@1.0.0',\n 'data_extraction']"]
            Pin["parse_tool_pin()\n'name' → 1.0.0 default\n'name@1' → major pin\n'name@1.2.3' → exact"]
            SReg["SkillRegistry (singleton)\nname → {version → class}\nguards: dup version → ValueError\nunknown pin → SkillVersionMismatch"]
            Live["live tool instances"]
        end
        Exec["AgentExecutor.run()\n(resolve failures: warn + continue)"]
        Skills["versioned skill classes\n(skill_version attribute on BaseSkill)"]
    end

    Cfg --> Exec --> Pin --> SReg --> Live
    Skills --> SReg

    style SReg fill:#d4edda
    style PinFlow fill:#f0f8ff
```

**Key wiring decisions after P6-5:**
- **Singleton-per-registry pattern, third instance** — `tool_registry`
  (Phase 3), `agent_library` (Phase 5), `skill_registry` (Phase 6) are the
  same shape: process-local singleton, idempotent registration, exposed for
  test isolation. No new infra concept is introduced.
- **Version coexistence, not migration** — several versions of a skill live
  side by side in the registry; a skill update never requires touching agent
  rows, and never needs an Alembic migration. `agent_config.tools` already
  stores pins as plain JSON, so **no schema change was needed**.
- **Graceful degradation on the request path** — an unresolvable pin is
  logged (warning, JSON → Docker logs) and the run continues without the
  tool; a privacy or availability failure in one skill can't take down the
  endpoint.

---

## Final Infrastructure Design — End of Phase 6

Topology unchanged from Phase 5: **3 containers, 3 published ports, one
bridge network, one egress path**. What changed is everything *inside* the
`api` container and the safety of the wire leaving it.

```mermaid
graph TB
    subgraph Host["Developer Machine / Server"]
        subgraph Network["Docker Compose bridge network"]
            subgraph UI["Container: ui (agentforge-ui) — Streamlit :8501"]
                UIApp["ui/app.py — REST client only\n(never sees raw PHI — API restores per-caller)"]
            end

            subgraph API["Container: api (agentforge-api) — FastAPI :8000"]
                Routers["auth / users / agents / library routers"]
                subgraph RunPipeline["AgentExecutor.run() — PHI shield path"]
                    L1["Layer 1: mask(input)\nbefore CrewAI"]
                    Resolve["skill_registry.resolve(pins)"]
                    Crew["CrewAI crew"]
                    Restore["restore(output)\nafter CrewAI"]
                end
                subgraph SkillLayer["Domain Skill Layer (Phase 6)"]
                    SReg["SkillRegistry\nname → {version → class}"]
                    Base["BaseSkill\n(Layer 2: input mask)"]
                    Fin["Finance ×4"]
                    Health["Healthcare ×3\n(Layer 3: output scrub)"]
                    Gen["General ×4"]
                end
                Masker["PHIMasker\n(regex, typed tokens,\nrun-scoped mapping)"]
                OpenAIC["OpenAIClient\n(rate limit + breaker)"]
                Startup["Lifespan:\nlog → seed templates →\nregister_builtin_skills → serve"]
            end

            subgraph DB["Container: agentforge-db — PostgreSQL :5432"]
                Tables["6 tables\n(agent_logs hold CODED text only)"]
                Vol["pgdata volume — PHI-free at rest"]
            end
        end

        subgraph Ports["Published Ports"]
            P8000["localhost:8000 → api"]
            P8501["localhost:8501 → ui"]
            P5432["localhost:5432 → db (dev only)"]
        end
    end

    OpenAI["OpenAI API (external HTTPS :443)\nreceives MASKED text only"]
    EnvFile[".env (env_file — single OPENAI_API_KEY)"]

    Browser["Browser / Postman"] --> P8000
    Browser --> P8501
    UIApp -->|"http://api:8000 (Docker DNS)"| Routers
    Routers --> RunPipeline
    L1 --> Masker
    Resolve --> SReg
    SReg --> Base
    Fin & Health & Gen --> Base
    Health -.->|"output scrub"| Masker
    Crew --> OpenAIC --> OpenAI
    Crew --> Restore
    Routers --> Tables
    Tables --> Vol
    EnvFile -.-> API
    Startup -.-> API

    style SkillLayer fill:#d4edda
    style RunPipeline fill:#d4edda
    style Masker fill:#cce5ff
```

**Docker networking at end of Phase 6:**

```
┌───────────────────────────────────────────────────────────────┐
│  Docker Compose default bridge network (unchanged from P5)     │
│                                                                │
│  ┌──────────────────┐  ┌───────────────┐  ┌─────────────────┐ │
│  │ api :8000        │  │ agentforge-db │  │ ui :8501        │ │
│  │ (FastAPI)        │◄►│ :5432         │  │ (Streamlit)     │ │
│  │                  │  │ (PostgreSQL)  │  │                 │ │
│  │ ──────────────── │  │               │  │ ─────────────── │ │
│  │ routers (P5)     │  │ 6 tables      │  │ REST only to    │ │
│  │ Executor ★ P6-4  │  │ PHI-free at   │  │ api:8000        │ │
│  │ SkillRegistry ★  │  │ rest (coded   │  │                 │ │
│  │ 11 skills ★      │  │ logs only)    │  │                 │ │
│  │ PHIMasker ★      │  │               │  │                 │ │
│  │ register_builtin │  │               │  │                 │ │
│  │ skills @startup★ │  │               │  │                 │ │
│  └───────┬──────────┘  └───────────────┘  └─────────────────┘ │
│          │                                                     │
│          │ HTTPS :443 — the ONLY egress,                       │
│          │ now carrying MASKED text only (Layer 1) ★           │
│          ▼                                                     │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  OpenAI API — single platform key via .env env_file      │  │
│  └──────────────────────────────────────────────────────────┘  │
│                                                                 │
│  ★ = new in Phase 6 (all in-process; no topology change)        │
└─────────────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **Phase 6 added zero containers, ports, volumes, or env vars** — the skill
  layer, registry, and masker are in-process modules inside the existing
  `api` image (`COPY . .` ships them; nothing to install or mount).
- **One chokepoint protects the one egress** — every OpenAI-bound byte passes
  through `AgentExecutor.run()`, where Layer 1 masking guarantees no
  identifier leaves the Docker network. Layers 2 and 3 are internal
  backstops, not boundary controls.
- **PHI-free everywhere at rest** — `agent_logs` store coded text, the
  `pgdata` volume never sees identifiers, and the Docker log stream carries
  only mask *counts*.
- **Docker DNS unchanged** — containers still reach each other by name
  (`postgres`, `api`); `DATABASE_URL` and the UI's `http://api:8000` are
  untouched.
- **Idempotent startup sequence** — logging → template seeds → skill
  registrations → serve; repeated boots are no-ops, matching Phase 5's
  seed-pipeline guarantees.
- **Skills add no network capability** — all eleven skills are pure compute;
  the container's outbound surface stays a single HTTPS destination.

---

## What Phase 6 Enables (Infrastructure View)

```
Startup: register skills → Pin resolve (registry) → Mask (Layer 1) → Crew + skills → OpenAI (masked) → Restore → safe logs/DB
     P6-4/5            P6-5                  P6-1            P6-2/3/4        egress       P6-1      P6-1
```

The infrastructure story of Phase 6 is *additive in-process growth with a
safety retrofit*: no container changed, but the request path inside the `api`
container gained a privacy chokepoint and a versioned capability layer. The
single-egress property Phase 4 established — and Phase 5 kept clean — is now
the property the whole compliance story (DPDP Act 2025) rests on. Phase 7's
Streamlit UI will consume this path over REST without ever seeing raw PHI,
and Phase 9's tests can exercise the full create→run→log flow deterministically
with no network at all.