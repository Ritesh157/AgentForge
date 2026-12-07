# AgentForge — Phase 6 System Design Evolution

> **Phase 6 — Domain Skills & PHI Masking**
>
> Documents how the system design evolved **through each sub-task** of Phase 6.
> Start from the Phase 5 platform (library of templates, bare tool scaffolding
> in the executor) and grow a full **domain capability layer** — the PHI
> masking pipeline, eleven finance/healthcare/general skills, and version-pinned
> skill resolution — reaching the final production-ready design at the end of
> Phase 6.

---

## Phase 6 — Domain Skills & PHI Masking

| Sub-task | Component | Responsibility |
|---|---|---|
| P6-1 | PHI Masking Pipeline | De-identify patient data before every OpenAI call; restore after |
| P6-2 | Finance Skills | `portfolio_analysis`, `risk_assessment`, `financial_reporting`, `market_research` |
| P6-3 | Healthcare Skills | `clinical_summarization`, `drug_interaction_check`, `diagnostic_assist` |
| P6-4 | General Skills | `document_qa`, `data_extraction`, `report_generation`, `web_search` |
| P6-5 | Skill Version Registry | Agents pin to skill versions in `AgentConfig.tools`; registry resolves pins |

---

## Starting Point — Design at End of Phase 5

Before Phase 6, the platform is complete but **domain-blind**: agents run from
templates, the executor can build a CrewAI crew with a tool list, and the LLD
already demands PHI masking as a hard rule — but there is no masking code, no
domain skills, and the `tools` config only resolves plain tool names.

```mermaid
graph TB
    Client["Client\n(Streamlit UI / REST)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router (/auth)"]
        AgentsRouter["agents_router (/api/agents)"]
        LibRouter["library_router (/api/library)"]
    end

    subgraph LibraryService ["AgentLibrary Service"]
        Build["build_agent_config()"]
    end

    subgraph ExecutorService ["AgentExecutor Service"]
        Base["BaseAgentExecutor\n(load_config)"]
        Real["AgentExecutor\n(CrewAI)"]
        ToolsCfg["config['tools']\n(plain names — nothing to resolve)"]
    end

    subgraph Tools ["Tool Layer (Phase 3)"]
        BaseTool["AgentForgeBaseTool\n(LangChain scaffolding)"]
        ToolReg["tool_registry\n(name → class)"]
    end

    subgraph Gap ["Hard rule — unimplemented"]
        PHI["PHI masking\n(spec'd in CLAUDE.md — no code)"]
        Skills["Domain skills\n(finance / healthcare / general — absent)"]
    end

    subgraph DB [PostgreSQL]
        AllTables["All Tables"]
    end

    Client --> API
    Build --> Real
    Real --> ToolsCfg
    BaseTool --> ToolReg

    style PHI fill:#f8d7da
    style Skills fill:#f8d7da
    style ToolsCfg fill:#f8d7da
```

**What's missing:** the red nodes. The executor has a tool list it cannot use,
and the privacy hard rule ("mask patient identifiers before ANY OpenAI call")
has no implementation. Phase 6 fills both gaps — **P6-1 first**, because every
healthcare skill depends on it.

---

### 6.1 — Initial Design (Before P6-1)

The naive design would be to mask identifiers with an NLP service or an LLM
prompt ("please redact names"). The chosen design rejects both: masking must
be **deterministic, offline, and reversible within a single run**.

```mermaid
graph LR
    Input["Raw input\n(with PHI)"]
    Naive1["NLP / external service\n(network dependency — rejected)"]
    Naive2["LLM redaction prompt\n(non-deterministic — rejected)"]
    Chosen["Regex patterns +\nper-run mapping\n(chosen)"]

    Input -.-> Naive1
    Input -.-> Naive2
    Input --> Chosen
```

**Design goal for P6-1:** a stateless-in-principle masker class whose only
state is the per-run token→original mapping, held in memory for the duration
of one agent run and never persisted or logged.
---

### 6.2 — After P6-1 · The PHI Masking Pipeline

**What was built**

- **`app/services/phi_masking.py`** — **created** with class `PHIMasker`:
  - `mask(text)` → `PHIMaskingResult` — scans the text against an ordered
    pattern list and replaces every identifier with a typed token
    `[[TYPE_n]]` (e.g. `[[NAME_1]]`, `[[PHONE_1]]`, `[[AADHAAR_1]]`),
    recording each original in a per-run `mapping` dict.
  - `restore(text, mapping)` — swaps tokens back to originals in the model's
    output; unknown/invented tokens are left untouched (safe no-op).
  - `PHIMaskingResult.__repr__` deliberately shows **only the token names,
    never the mapping** — even debugging output cannot leak PHI.
  - Module-level `mask_phi()` / `restore_phi()` convenience functions.
- **Entities masked** (order matters — structured identifiers first, then
  free-text names, so names inside already-masked spans are not double-masked):
  email, Aadhaar (12-digit), ABHA (16-digit health ID), PAN (5+4+1 format),
  phone (international and Indian 10-digit), MRN / patient-id labels, and
  common Indian given + family names.

**Key design decisions**

1. **Deterministic regex, not AI** — masking itself must never hallucinate or
   need the network; regexes give exact, repeatable behaviour and are unit
   testable without any OpenAI key.
2. **Typed, numbered tokens** — `[[NAME_1]]` is shaped to survive CrewAI
   prompt templating and LLM rephrasing, and can never collide with real text.
3. **Conservative name detection** — only known first/surname patterns are
   masked; unknown capitalised words are left alone so ordinary prose is not
   mangled. Structured identifiers are always caught by exact format.
4. **The mapping is run-scoped and ephemeral** — held in memory only, never
   logged (only the *count* of masked identifiers is logged) and never
   persisted.
5. **Honest limitations** — free-text name coverage is documented; the
   healthcare skills are designed to send structured fields, which are masked
   with certainty.

```mermaid
graph TB
    subgraph Masker ["PHIMasker (NEW)"]
        Patterns["Ordered pattern list\nEMAIL → AADHAAR → ABHA → PAN →\nPHONE → MRN → NAME"]
        Mask["mask(text)"]
        Restore["restore(text, mapping)"]
        Result["PHIMaskingResult\n(masked_text + mapping)\nrepr: tokens only"]
    end

    Raw["Raw input\n'Priya Sharma, +91 98765...,\nAadhaar 1234 5678 9012'"]
    Masked["Masked text\n'[[NAME_1]], [[PHONE_1]],\nAadhaar [[AADHAAR_1]]'"]
    Key["mapping (in-memory only,\nnever logged, never persisted)"]
    Out["Model output with tokens\n→ restore() → real names"]

    Raw --> Mask --> Patterns
    Mask --> Masked
    Mask --> Result
    Result --> Key
    Masked -.-> Out
    Key -.-> Restore
    Restore --> Out

    style Masker fill:#d4edda
    style Key fill:#fff3cd
```

---

### 6.3 — After P6-2 · Finance Skills

**What was built**

- **`app/skills/base_skill.py`** — **created** with class `BaseSkill`: the
  shared base for every domain skill. Built on the Phase 3
  `AgentForgeBaseTool` LangChain scaffolding, so skills plug into the existing
  `tool_registry` and executor without changes. It owns the contract every
  skill inherits:
  - `execute(input_data)` — abstract; subclasses return a structured dict.
  - `_to_dict()` — normalises input (dict as-is, JSON string parsed, invalid
    input wrapped as `{"raw_input": ...}` so a bad input **never crashes the
    agent run**).
  - `_run()` — the LangChain entry point: parses input, **masks PHI in the
    input first** (defence in depth — see 6.5), logs the call, executes, and
    serialises the result to JSON.
- **`app/skills/finance.py`** — **created** with four skills, each a
  deterministic, offline `BaseSkill` subclass:

| Skill | Structured output |
|---|---|
| `portfolio_analysis` | Allocation percentages, concentration metrics, performance vs benchmark |
| `risk_assessment` | Market/credit/liquidity exposure with risk ratings |
| `financial_reporting` | Structured report sections from raw figures |
| `market_research` | Market overview, trends, sentiment |

- `register_finance_skills()` — registers all four into the global
  `tool_registry` (idempotent).

**Key design decisions**

1. **Skills are calculators, not storytellers** — every skill is pure
   computation on its input: same input → identical output, always. Creative
   language is left to the LLM crew *on top of* the skill's solid facts.
2. **No network, no keys** — skill code never calls the API and never holds
   credentials; `web_search` even ranks only *supplied* results.
3. **Structured dicts, not prose** — the skill/LLM division of labour: the
   skill measures, the crew reasons and explains. This keeps financial numbers
   exact (no rounding drift from an LLM) and keeps the LLM's job to language.
4. **Graceful degradation** — malformed input produces a "missing data"
   report, never an exception that kills the run.

```mermaid
graph TB
    subgraph SkillBase ["BaseSkill (NEW — extends AgentForgeBaseTool)"]
        Contract["execute() — abstract, returns dict"]
        Normalise["_to_dict() — bad input →\nraw_input wrapper (never crashes)"]
        Entry["_run() — parse → mask → log →\nexecute → JSON"]
    end

    subgraph Finance ["Finance Skills (NEW)"]
        PA["portfolio_analysis"]
        RA["risk_assessment"]
        FR["financial_reporting"]
        MR["market_research"]
    end

    Reg["register_finance_skills()\n→ tool_registry (idempotent)"]

    Finance --> SkillBase
    Finance --> Reg

    style SkillBase fill:#d4edda
    style Finance fill:#d4edda
```

---

### 6.4 — After P6-3 · Healthcare Skills

**What was built**

- **`app/skills/healthcare.py`** — **created** with three skills:

| Skill | Structured output |
|---|---|
| `clinical_summarization` | Structured summary against canonical note sections (complaint, history, examination, diagnosis, medications, plan) |
| `drug_interaction_check` | Drug-drug and drug-allergy conflict findings |
| `diagnostic_assist` | Differential diagnoses, red flags, urgency rating, suggested investigations |

- **Output-side PHI scrubbing** — a `_scrub_phi()` helper walks every
  structured result and masks any identifier found in it, *after* the skill
  computed. Healthcare skills therefore mask inputs **and** outputs.
- `register_healthcare_skills()` — registers all three into `tool_registry`.

**Key design decisions**

1. **Defence in depth** — the input is already masked by `BaseSkill._run`
   (and earlier by the executor); output scrubbing is a *second*, independent
   layer so a structured result can never smuggle a name, phone or Aadhaar
   number toward the OpenAI call.
2. **Clinician-first guardrail** — `diagnostic_assist` output always carries
   a "not a diagnosis" disclaimer: the skill *supports* clinical reasoning,
   it never replaces it.
3. **Canonical sections** — summarisation maps onto fixed note sections, so
   downstream skills (interaction check) can rely on a predictable structure.
4. **Synthetic data only** — per the project hard rule, everything tested and
   shipped runs on synthetic patient data until privacy review.

```mermaid
graph TB
    subgraph Healthcare ["Healthcare Skills (NEW)"]
        CS["clinical_summarization"]
        DI["drug_interaction_check"]
        DA["diagnostic_assist\n(+ 'not a diagnosis' disclaimer)"]
    end

    InMask["Layer 1 — executor masks\nagent input"]
    InMask2["Layer 2 — BaseSkill._run\nmasks skill input"]
    OutMask["Layer 3 — _scrub_phi\nmasks skill OUTPUT"]
    Masker["PHIMasker (P6-1)"]

    Raw["Raw clinical note\n(PHI present)"]
    Safe["PHI-safe structured result\n→ safe for OpenAI call"]

    Raw --> InMask --> InMask2 --> Healthcare
    Healthcare --> OutMask --> Masker
    OutMask --> Safe

    style Healthcare fill:#d4edda
    style Masker fill:#cce5ff
```

---

### 6.5 — After P6-4 · General Skills & Executor Wiring

**What was built**

- **`app/skills/general.py`** — **created** with four cross-domain skills:
  `document_qa` (answer over a supplied document), `data_extraction` (pull
  structured fields from unstructured text), `report_generation` (formatted
  Markdown report from sections), `web_search` (rank/filter already-fetched
  results — never a live HTTP call).
- **`app/services/agent_executor.py`** — **extended**: `run()` now
  (1) masks `input_text` with `PHIMasker` **before any OpenAI call**,
  (2) runs the CrewAI crew on the masked input, and (3) restores tokens in
  the output via `masker.restore(output, mapping)` — so the caller sees real
  names while the outside world saw only tokens.
- **`app/main.py`** — **extended**: `register_builtin_skills()` called at
  startup (after template seeding), registering all eleven skills into the
  global `tool_registry`. Idempotent, like template seeding.

**The three masking layers, now all live:**

| Layer | Where | Protects |
|---|---|---|
| 1 | `AgentExecutor.run()` | The agent's whole input, before CrewAI/OpenAI |
| 2 | `BaseSkill._run()` | Any PHI that slipped into a skill's input (even finance skills) |
| 3 | Healthcare `_scrub_phi()` | The skill's structured output, before it reaches OpenAI |

```mermaid
graph TB
    Client["Client run request\n(raw input, PHI present)"]

    subgraph Executor ["AgentExecutor.run() (extended)"]
        Mask1["Layer 1: PHIMasker.mask(input)"]
        Resolve["resolve tools from config\n(plain names — for now)"]
        Crew["CrewAI crew\non masked input"]
        Restore["masker.restore(output)\n(tokens → real names)"]
    end

    OpenAI["OpenAI API\n(sees ONLY masked text)"]

    subgraph Skills11 ["11 Registered Skills (main.py startup)"]
        Fin["4 finance"]
        Health["3 healthcare\n(+ output scrub — Layer 3)"]
        Gen["4 general"]
    end

    ToolReg["tool_registry\n(name → class)"]
    Log["AgentLog\n(coded text only — no PHI)"]

    Client --> Mask1 --> Crew
    Resolve --> Skills11
    Crew --> OpenAI
    Crew --> Restore --> Client
    Skills11 --> ToolReg
    Crew --> Log

    style Mask1 fill:#d4edda
    style Restore fill:#d4edda
    style Skills11 fill:#d4edda
```

---

### 6.6 — After P6-5 · The Versioned Skill Registry

**What was built**

- **`app/skills/registry.py`** — **created** with class `SkillRegistry`
  (global instance `skill_registry`):
  - `register(tool_class)` — stores classes as `name → {version → class}`;
    identical re-registration is a no-op; the same name with a *different*
    version raises `ValueError`.
  - `parse_tool_pin(pin)` — accepts `"name"` (→ default `1.0.0`),
    `"name@1"` (major pin), or `"name@1.2.3"` (exact pin); malformed pins
    raise `SkillVersionMismatch`.
  - `resolve(pins)` — turns an agent's `AgentConfig.tools` pin list into live
    tool instances; `get(name, version)` for single lookups.
- **`app/skills/base_skill.py`** — `skill_version` attribute (default
  `"1.0.0"`); bumped whenever a skill's input/output contract changes.
- **`app/services/agent_executor.py`** — **extended again**: tool resolution
  now goes through `skill_registry.resolve(config["tools"])` instead of the
  bare `tool_registry`, so version pins work end-to-end.

**Key design decisions**

1. **Several versions side by side** — a skill can ship v1 and v2 together;
   updating a skill can never silently break a production agent.
2. **Pinning semantics** — bare name resolves at *creation time* and is
   stored as the exact version (so what the agent got is what it keeps);
   `@1` allows patch/minor updates within a major; `@1.2.3` is frozen.
3. **Fail loudly, never guess** — an unknown name or unregistered version
   raises `SkillVersionMismatch`; the executor logs the resolution failure and
   continues without the tool rather than running with a wrong one.
4. **Version lives on the skill** — `skill_version` is the skill's own
   declaration, so registry and skill can never disagree.

```mermaid
graph TB
    subgraph Registry ["SkillRegistry (NEW — global skill_registry)"]
        Store["name → {version → class}\ne.g. drug_interaction@1 → class\n     drug_interaction@2 → class"]
        Parse["parse_tool_pin()\n'name' / 'name@1' / 'name@1.2.3'"]
        Resolve["resolve(pins) → live instances"]
        Guard["same name + new version → ValueError\nunknown pin → SkillVersionMismatch"]
    end

    Cfg["AgentConfig.tools\n['clinical_summarization@1.0.0',\n 'data_extraction']"]
    Exec["AgentExecutor.run()\n(config['tools'] pins)"]
    Skills["Versioned skill classes\n(skill_version attribute)"]
    Live["Live tool instances\nfor the crew"]

    Cfg --> Exec --> Resolve
    Parse --> Resolve
    Resolve --> Store
    Store --> Guard
    Skills --> Store
    Resolve --> Live

    style Registry fill:#d4edda
```

---

## Final Design — End of Phase 6

The complete system after all five sub-tasks: the Phase 5 platform plus a
versioned domain-skill layer and a three-layer PHI privacy shield wired
through the executor.

```mermaid
graph TB
    Client["Client\n(Streamlit UI / REST)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router (/auth)"]
        AgentsRouter["agents_router (/api/agents)"]
        LibRouter["library_router (/api/library)"]
        UsersRouter["users_router (/users)"]
    end

    subgraph LibraryService ["AgentLibrary Service (Phase 5)"]
        Build["build_agent_config()\n(tools list with pins)"]
    end

    subgraph ExecutorService ["AgentExecutor Service (extended)"]
        MaskIn["Layer 1: PHIMasker.mask(input)\nbefore every OpenAI call"]
        Resolve["skill_registry.resolve(tools pins)"]
        Crew["CrewAI crew (masked input)"]
        MaskOut["PHIMasker.restore(output)\ntokens → real names"]
    end

    subgraph SkillLayer ["Domain Skill Layer (NEW — Phase 6)"]
        SkillReg["SkillRegistry\nname → {version → class}\npin parsing + guards"]
        Base["BaseSkill\n(execute contract,\ninput mask — Layer 2,\nskill_version)"]
        Fin["Finance (4)"]
        Health["Healthcare (3)\n(+ output scrub — Layer 3)"]
        Gen["General (4)"]
        Startup["main.py: register_builtin_skills()\n(idempotent startup)"]
    end

    subgraph Privacy ["PHI Shield (NEW — Phase 6)"]
        Masker["PHIMasker\n(regex patterns, typed tokens)"]
        Key["per-run mapping\n(in-memory only,\nnever logged/persisted)"]
    end

    subgraph AuthLayer ["AuthManager"]
        JWT["JWT + RBAC"]
    end

    subgraph DB [PostgreSQL]
        AllTables["All Tables\n(AgentLog stores coded text only)"]
    end

    OpenAI["OpenAI API\n(sees only masked text)"]

    Client --> API
    AuthRouter --> AuthLayer
    UsersRouter --> JWT
    AgentsRouter --> JWT
    LibRouter --> JWT

    LibRouter --> Build
    Build --> ExecutorService
    AgentsRouter --> ExecutorService

    MaskIn --> Masker
    MaskIn --> Key
    Resolve --> SkillReg
    SkillReg --> Base
    Startup --> Fin & Health & Gen
    Fin & Health & Gen --> Base
    Base --> Masker
    Health -.->|"output scrub"| Masker
    Resolve --> Crew
    Crew --> OpenAI
    Crew --> MaskOut
    MaskOut --> Client
    Crew --> DB

    style SkillLayer fill:#d4edda
    style Privacy fill:#d4edda
    style MaskIn fill:#cce5ff
    style MaskOut fill:#cce5ff
    style Key fill:#fff3cd
```

---

## Key Architectural Principles (Phase 6)

1. **Privacy by Architecture, Not Policy** — the PHI shield is enforced in
   code at three independent layers (executor input, skill input, healthcare
   output). No layer trusts another; removing any one still leaves the others
   working (defence in depth).
2. **Deterministic Where It Counts** — masking and all skills are pure,
   repeatable computation; the LLM is used only where language creativity adds
   value, never for the safety-critical or numeric steps.
3. **The Mapping Never Escapes** — the token→original key lives only in one
   run's memory, is never logged (counts only), never persisted, and even
   `__repr__` refuses to print it.
4. **Skills Are Data-Adjacent, Not Networked** — no skill makes an API call
   or holds a credential; they measure and return structured dicts, keeping
   the trust boundary identical to the Phase 3 tool contract.
5. **Version Pinning for Stability** — agents pin to skill versions; several
   versions coexist in the registry; updates can never silently break
   production agents (same discipline as pinned package dependencies).
6. **Grace Over Crash** — malformed input yields a "missing data" report, not
   an exception; unresolvable tools are logged and skipped rather than
   aborting the run.
7. **Idempotent Startup** — skill registration (like Phase 5 template
   seeding) is a no-op on repeat, so restarts and multi-worker boots are safe.

---

## What Phase 6 Enables

Before Phase 6, users could **create agents from templates** (Phase 5) — but
the agents were generic chat workers, and sending a patient note to OpenAI
would have violated the project's own hard rule. Phase 6 adds the two things
that make the platform deployable in a regulated domain:

```
Pick Template → Agent has real skills → Input auto-masked → Crew reasons → Output restored & logged safely
     P5-2            P6-2/3/4               P6-1               P3           P6-1 + P6-5 pins
```

The masking pipeline (P6-1) is the foundation every healthcare skill depends
on; the skill families (P6-2/3/4) give agents domain depth; the versioned
registry (P6-5) makes that depth maintainable in production. Phase 9 can now
test the full create→run→log flow against a *safe* pipeline, and Phase 7's UI
will expose all of it without ever seeing raw PHI — the API returns only
coded text until the executor restores it for the authorised caller.