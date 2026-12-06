# AgentForge — Phase 6 System Design Evolution

## Phase 6 — Domain Skills & Privacy Shield

This document traces how the AgentForge system design **evolved during Phase 6**, starting from the simplest design that solved each sub-task and growing it into the final, production-grade design. Each stage includes a Mermaid diagram of the system as it stood at that point.

> **Legend:** 🟢 new in this stage · ⚪ unchanged from previous stage

---

## Starting Point — Design at End of Phase 5

At the end of Phase 5 the platform could: authenticate users (Phase 2), store agents and configs (Phase 1), run them through an `AgentExecutor` → CrewAI → OpenAI pipeline (Phase 3), expose CRUD + library templates (Phases 4–5).

What it **could not** do:
- Do any *real domain work* — the executor had a `tool_registry`, but no tools were registered, so agents had no hands.
- Protect patient privacy — nothing stood between agent input and the OpenAI API.
- Control skill changes — tool names were free strings with no versioning or validation.

```mermaid
graph TD
    UI[Streamlit UI] -->|REST| API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> EX[AgentExecutor]
    EX --> CREW[CrewAI Crew]
    CREW --> LLM[OpenAI]
    EX -.-> TR[tool_registry<br/>EMPTY - no tools]

    style TR stroke-dasharray: 5 5
```

---

### 6.1 — Initial Design (Before P6-1)

The starting shape for the phase: a plain pass-through executor. Whatever the user submits goes straight into the CrewAI crew and out to OpenAI. Skills would later plug in at the `tools` slot; privacy was simply not part of the design yet.

```mermaid
graph TD
    UI[Streamlit UI] -->|REST| API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> EX[AgentExecutor]
    EX --> CREW[CrewAI Crew]
    CREW --> LLM[OpenAI<br/>sees ALL text]

    style LLM fill:#ffcdd2
```

**Design problem:** in healthcare, this path leaks patient identities to a third party on every run — a direct violation of the DPDP Act rule the project commits to.

---

### 6.2 — After P6-1 · PHI Masking Pipeline

**First simple design:** a standalone `phi_masking` package with a masker class offering two operations:

- `mask(text)` → replaces detected identifiers (names, DOB, address, phone, email, MRN, Aadhaar-style, PAN-style) with typed tokens `[[NAME_1]]`, `[[PHONE_1]]`, … and returns a **mapping table**.
- `restore(text, mapping)` → swaps tokens back to real values.

Wired into the executor as a *sandwich* around the LLM call: mask input → run crew → restore output. The mapping lives only in memory for the run, never in logs or the database.

```mermaid
graph TD
    IN[User input] --> M[🟢 PHI Masker<br/>mask text + mapping]
    M --> EX[AgentExecutor]
    EX --> CREW[CrewAI Crew]
    CREW --> LLM[OpenAI<br/>sees only tokens]
    LLM --> R[🟢 PHI Restorer<br/>restore output]
    R --> OUT[Answer to user]
    M -.->|in-memory only| MAP[(Mapping<br/>never logged)]

    style LLM fill:#c8e6c9
    style MAP stroke-dasharray: 5 5
```

**Why this design:**
- Deterministic, regex-based detection — no network, no external NLP service, fully testable offline.
- Masking happens *before* data leaves the process, so leakage is structurally impossible rather than policy-dependent.
- Typed tokens preserve sentence meaning, so the AI's answers stay useful.

**Design gap left open:** skills still don't exist — agents still have no domain abilities.

---

### 6.3 — After P6-2 · Finance Skills

**First simple design:** an `app/skills/` package with one `BaseSkill` base class (extends LangChain's `BaseTool`, adding a `domain` field and logging) and a single domain module, `finance.py`, containing four skill classes. Each skill takes structured JSON in and returns a structured dict out; the crew reasons over that output.

Registration is a plain function `register_finance_skills()` that pushes each class into the **existing global `tool_registry`** (built in Phase 3) by name. The executor already resolved tool names from `AgentConfig.tools` — so the first design *reused the Phase 3 extension point instead of inventing a new one*.

```mermaid
graph TD
    EX[AgentExecutor] -->|tool names from config| TR[⚪ tool_registry<br/>global by name]
    TR --> F[🟢 finance skills<br/>portfolio_analysis · risk_assessment<br/>financial_reporting · market_research]
    F -->|structured dict| CREW[CrewAI Crew]
    CREW --> LLM[OpenAI]

    style F fill:#c8e6c9
```

**Why this design:**
- One base class = one contract: structured input in, structured output out.
- Reusing `tool_registry` meant zero changes to the executor to make skills usable.
- Domain modules (one file per domain) keep finance code out of healthcare code.

**Design gap left open:** other domains missing; and every skill is an unversioned name — a future change to a skill would silently alter every agent using it.
---

### 6.4 — After P6-3 · Healthcare Skills

**Evolution:** add `healthcare.py` to the same skills package with three skills — `clinical_summarization`, `drug_interaction_check`, `diagnostic_assist`. No new machinery: the pattern established by finance (base class + domain module + register function) is simply **repeated per domain**, which is the point of a good base design.

One healthcare-specific refinement: these skills accept **structured fields** (medicine lists, symptom codes, record data). The masking pipeline already handles structured fields, so healthcare agents get skill functionality *and* privacy together.

```mermaid
graph TD
    EX[AgentExecutor] --> TR[⚪ tool_registry]
    TR --> F[⚪ finance skills]
    TR --> H[🟢 healthcare skills<br/>clinical_summarization<br/>drug_interaction_check<br/>diagnostic_assist]
    H -->|structured output| CREW[CrewAI Crew]
    PHI[🟢 PHI masker/restorer] -.protects.-> EX

    style H fill:#c8e6c9
```

**Why this design:**
- Horizontal scaling of the skill library without touching the executor, registry or router — each new domain is one new file plus one register call.
- Skills stay decision-*support* tools (suggestions, flags, summaries); the human professional remains the decision maker.

**Design gap left open:** no general-purpose abilities; every agent still re-declares domain-specific tools even for universal tasks like "answer questions about this document".

---

### 6.5 — After P6-4 · General Skills

**Evolution:** add `general.py` with four domain-independent skills — `document_qa`, `data_extraction`, `report_generation`, `web_search`. With this, the skill library covers three tiers:

| Tier | Examples | Used by |
|---|---|---|
| Finance | portfolio analysis, risk, reporting, market research | finance agents |
| Healthcare | summarisation, interaction check, diagnostic assist | healthcare agents |
| General | document QA, extraction, report generation, web search | **any** agent |

```mermaid
graph TD
    EX[AgentExecutor] --> TR[⚪ tool_registry]
    TR --> F[⚪ finance skills]
    TR --> H[⚪ healthcare skills]
    TR --> G[🟢 general skills<br/>document_qa · data_extraction<br/>report_generation · web_search]
    G --> CREW[CrewAI Crew]

    style G fill:#c8e6c9
```

**Why this design:**
- The three-tier split mirrors how teams actually work: department specialists plus shared office tools.
- A general skill needs no domain awareness — it operates on whatever structured data the crew hands it, keeping it reusable everywhere.

**Design gap left open — the one Phase 6 was not finished without:** skills are still addressed by **bare name only**. There is no version, no validation that a configured tool even exists, and no way to improve a skill without silently changing the behaviour of every agent that uses it.

---

### 6.6 — After P6-5 · Skill Versioning (Version Pins)

**Final design stage.** Three coordinated changes turn the skill library from a loose name-registry into a governed catalogue:

1. **Every skill carries a version.** `BaseSkill` gains a `skill_version` field (default `"1.0.0"`); it is bumped whenever the skill's input/output contract changes.
2. **A versioned registry replaces bare-name lookup.** New `app/skills/registry.py` provides a `SkillRegistry` mapping `name → {version → class}`, so several versions of one skill coexist. Pins are strings: `"risk_assessment"` (latest registered), `"risk_assessment@1.0.0"` (exact), `"risk_assessment@1"` (major). The domain register-functions now register into this registry and mirror into the old `tool_registry` for backward compatibility.
3. **Validation at the API boundary.** Agent create/update passes `config.tools` through `SkillRegistry.validate()`: unknown skill, unregistered version or malformed pin → **400 immediately**; bare names are normalised to explicit pins (`"risk_assessment"` → `"risk_assessment@1.0.0"`) before storage. At run time the executor resolves pins via `SkillRegistry.resolve()` — exact version wins; a major pin picks the highest matching version.

```mermaid
graph TD
    subgraph Write path
        API[FastAPI create/update] --> V[🟢 _validate_tool_pins]
        V -->|validate| SR[🟢 SkillRegistry<br/>name → version → class]
        V -->|bad pin → 400| ERR[HTTP 400]
        V -->|normalised pins| DB[(PostgreSQL<br/>AgentConfig.tools<br/>name@version)]
    end

    subgraph Run path
        DB --> EX[AgentExecutor]
        EX -->|resolve pins| SR
        SR -->|exact class for pinned version| TOOLS[Tool instances]
        TOOLS --> CREW[CrewAI Crew]
        PHI[⚪ PHI masker/restorer] -.protects.-> EX
    end

    subgraph Catalogue
        REG[register_finance_skills<br/>register_healthcare_skills<br/>register_general_skills] -->|register + mirror| SR
        SR -.mirror.-> TR[⚪ tool_registry<br/>backward compatible]
    end

    style SR fill:#c8e6c9
    style V fill:#c8e6c9
```

**Why this design:**

| Design choice | Why it matters |
|---|---|
| Version on the class, not in a DB table | The version travels with the code — the catalogue can never drift from what is actually shipped. |
| `name → {version → class}` (not `name → class`) | Multiple versions coexist; improving a skill never breaks an agent pinned to the old one. |
| Strict `validate()` at write, lenient `resolve()` at run | Bad configuration is rejected where it can be fixed (save time); a stray bad pin at run time degrades one agent, never crashes the platform. |
| Normalisation on save | What the approval process saw is exactly what gets stored — pinned behaviour is written down, not implied. |
| Mirror to old `tool_registry` | Phase 3's extension point keeps working; no downstream breakage. |

---

## Final Design — End of Phase 6

The complete Phase 6 system: privacy-protected execution, a three-tier skill catalogue, and version-governed skill resolution.

```mermaid
graph TD
    UI[Streamlit UI] -->|REST| API[FastAPI]
    API --> DB[(PostgreSQL<br/>agents + configs + logs)]
    API -->|validate tool pins| SR

    subgraph Skill catalogue
        SR[🟢 SkillRegistry<br/>name → version → class]
        F[finance: 4 skills] -->|register| SR
        H[healthcare: 3 skills] -->|register| SR
        G[general: 4 skills] -->|register| SR
    end

    API --> EX[AgentExecutor]
    EX -->|1. mask input| PHI[🟢 PHI masker]
    PHI -->|2. anonymous text| CREW[CrewAI Crew]
    SR -->|3. resolve pinned skills| CREW
    CREW -->|4. OpenAI sees only tokens| LLM[OpenAI]
    LLM -->|5. output| REST[🟢 PHI restorer]
    REST -->|6. restored answer| EX
    EX -->|7. log run| DB

    style SR fill:#c8e6c9
    style PHI fill:#c8e6c9
```

**The seven-step run, in one line each:** the executor masks identifiers → the crew gets anonymous text plus exactly the skill versions the agent pinned → OpenAI reasons over that → the restorer puts real values back → the run is logged. Identities never leave; behaviour never drifts.

---

## Key Architectural Principles (Phase 6)

1. **Safety by construction, not by policy.** Masking is a mandatory step inside the executor's run path — the unsafe path does not exist.
2. **One contract, many domains.** Every skill follows the same shape (structured in → structured out → registered by name+version); adding a domain is one file, never a redesign.
3. **Reuse the existing extension point.** Phase 3's `tool_registry` and executor tool-resolution were kept and mirrored — Phase 6 extended the system rather than replacing it.
4. **Validate at the boundary, degrade at runtime.** Writes are strict (400 on any bad pin); runs are forgiving (skip unresolvable pins, log a warning) so one bad entry cannot take down an agent.
5. **Change is governed.** Skills evolve as *new versions*; agents pin versions at save time; upgrades are deliberate, validated and recorded in the agent's config.

## What Phase 6 Enables

- **Real domain work:** 11 registered skills across finance, healthcare and general tiers — agents finally have hands.
- **Privacy compliance:** the DPDP-driven masking rule is enforced by the machine on every run, with synthetic data safe until privacy review approves real data.
- **Regulated-industry trust:** version pins mean an approved agent's behaviour is frozen until someone deliberately, verifiably upgrades it.
- **Foundation for Phase 7:** the Streamlit frontend can present the skill catalogue, show pinned versions, and rely on the API's 400s to keep every saved configuration valid.