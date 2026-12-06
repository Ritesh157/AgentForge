# Phase 6 Explained — Domain Skills & Patient Privacy

> **For non-technical readers** (interview board, stakeholders, product owners)  
> *No code needed to understand this — just the ideas and why they matter.*

---

## What is Phase 6?

Phase 6 gave our AI agents **real abilities** and **protected patient privacy**.

Phase 3 (see the earlier document) built the *engine room* — the machinery that runs an agent. But an engine without tools is just a motor. Phase 6 is where we gave the engine two things it badly needed:

1. **Hands** — a library of ready-made *skills* (called tools in the code) that agents can use to actually *do* things: analyse a portfolio, check a drug interaction, summarise a report.
2. **A privacy shield** — a masking pipeline that strips patient identities out of text *before* it ever leaves our system for the AI provider, and puts them back afterwards.

One task in Phase 6 was mandatory, not optional: our platform handles healthcare data from India, so Indian privacy law (the DPDP Act) applies. A real patient's name, phone number or patient-ID must **never** reach an outside AI service unmasked. Phase 6 builds that guarantee into the system itself — not as a rule people have to remember, but as a step the machine performs automatically.

---

## The Big Picture — Where Phase 6 Fits

```
User's agent runs a task
        │
        ▼
AgentExecutor (the conductor, built in Phase 3)
        │
        ├──► PHI Masker  ──►  hides patient identities
        │                          │
        ▼                          ▼
   OpenAI (the brain)  ◄──  only sees anonymous text
        │
        ▼
   Skills (finance / healthcare / general)
        │
        ▼
   PHI Restore  ──►  puts real names & IDs back in the final answer
```

In simple words:

1. An agent starts a task that involves text.
2. If that text contains a patient's identity, the **masker** replaces it with a code like `[[NAME_1]]`.
3. The AI brain (OpenAI) only ever sees the anonymous version.
4. The agent's **skills** do the actual domain work on the data.
5. When the answer comes back, the **restorer** swaps the codes back to the real values — inside our system, where they belong.

---

## Task 1 — The Privacy Shield (PHI Masking)

**Files:** `app/phi_masking/` and `app/services/phi_masking.py`

**What it does:**  
Before any text is sent to an outside AI service, the system scans it for patient identifiers — names, dates of birth, addresses, phone numbers, emails, patient record numbers, Aadhaar-style numbers, PAN-style tax numbers — and replaces each one with a neutral placeholder.

**The analogy:**  
Think of a hospital sending a case for review to an outside specialist. The case file arrives with the patient written as *"Patient A, DOB 03/—, Phone ——–"*. The specialist gives excellent advice about *"Patient A"* without ever learning who that is. Afterwards, our own reception desk (which holds the private register) puts the real name back on the report. That is exactly what the masker and restorer do — the outside brain works on *"Patient A"*, our system puts the real person back.

**Why we built it this way:**

| Design choice | Why it matters |
|---|---|
| **Mask before the AI call, restore after** | Identities physically cannot leak — they are removed *before* the text leaves the building, not filtered on the way out. |
| **Typed placeholders** like `[[NAME_1]]`, `[[PHONE_1]]` | The AI still understands the *shape* of the sentence ("a person called X phoned on Y"), so its answers stay useful — it just can't know *who*. |
| **Private key-map, memory only** | The code-to-real-value map lives only while one task runs. It is never written to disk and never printed in logs, so there is nothing to steal later. |
| **Runs automatically inside the executor** | No human has to remember to "mask the file". The machine does it on every single run — the safe path is the *only* path. |

**The hard rule this enforces:**  
*"Synthetic patient data only until a privacy review approves real data; mask patient identifiers before any OpenAI call; keep identifiers out of logs."* — this is a standing rule of the project, and Phase 6 is where the system itself obeys it.

---

## Task 2 — The Finance Skills

**File:** `app/skills/finance.py`

**What it does:**  
Four ready-made skills for financial work:

| Skill | What it does, in plain words |
|---|---|
| `portfolio_analysis` | Looks at a list of investments (shares, bonds…) and reports how the portfolio is spread and how it performed. |
| `risk_assessment` | Takes a list of exposures (big bets, single companies, bonds…) and produces a risk rating with reasons. |
| `financial_reporting` | Turns raw numbers into a clean, structured financial summary. |
| `market_research` | Organises market information into a comparable, decision-ready snapshot. |

**The analogy:**  
These are like **pre-trained specialists** an analyst can call on. Instead of making the AI improvise arithmetic and spreadsheets every time, we hand it a colleague who *always* returns the numbers in the same clean format — totals, percentages, verdicts — which the AI then explains in plain language.

**Why structured output matters:**  
Each skill receives its input as clean data (lists, numbers) and returns a clean report (key figures, ratings, short reasons). The AI's job is then only the part it is genuinely good at — *explaining and deciding* — not the part calculators are better at. That makes answers more reliable and easier to audit.

---

## Task 3 — The Healthcare Skills

**File:** `app/skills/healthcare.py`

**What it does:**  
Three ready-made skills for clinical work:

| Skill | What it does, in plain words |
|---|---|
| `clinical_summarization` | Condenses a long patient record into a short, structured summary a doctor can read in seconds. |
| `drug_interaction_check` | Given a list of medicines, flags known harmful combinations. |
| `diagnostic_assist` | Given symptoms and findings, suggests possible causes — as *suggestions for a clinician*, never as a diagnosis. |

**The analogy:**  
Think of these as the **checklists and reference cards** every good clinician keeps at hand. The skill doesn't replace the doctor; it makes sure the obvious things — the drug clash, the missing summary field — are never overlooked. The human professional stays in charge of the decision.

**How privacy and skills work together:**  
These skills are designed to receive *structured fields* (age, medicine list, symptoms). The masking pipeline masks structured fields too, so a healthcare agent can run its skills on sensitive records while the AI outside still only ever sees `[[NAME_1]]`-style placeholders.

---

## Task 4 — The General Skills

**File:** `app/skills/general.py`

**What it does:**  
Four domain-independent skills any agent can use:

| Skill | What it does, in plain words |
|---|---|
| `document_qa` | Answers questions about a document. |
| `data_extraction` | Pulls out the key facts (dates, amounts, names of things) from messy text. |
| `report_generation` | Assembles collected information into a formatted report. |
| `web_search` | Looks up information from the web. |

**The analogy:**  
If the finance and healthcare skills are **department specialists**, the general skills are the **common office tools** — the stapler, the filing cabinet, the search engine — that every department uses. A finance agent and a healthcare agent can both answer a question about a document without each of them rebuilding that ability.

---

## Task 5 — Skill Versioning (Version Pins)

**Files:** `app/skills/base_skill.py`, `app/skills/registry.py`, plus the agent save/update rules

**The problem it solves:**  
Suppose we improve `risk_assessment` next year — maybe it now returns two extra scores. If every running agent silently jumped to the new behaviour, an agent that a compliance team *approved last quarter* would quietly start behaving differently today. That is dangerous in finance and healthcare.

**The analogy:**  
It works like **specifications on a building project**. When an agent is set up, it *pins* the exact version of each skill it uses — written into its configuration like *"risk_assessment, version 1.0.0"*. If we later release version 2.0.0, existing agents **keep using what they pinned**. Only an agent that someone deliberately updates moves to the new version — and that update goes through the same validated process as any change.

**What the system does about it:**

| Mechanism | What it means |
|---|---|
| **Every skill carries a version number** | Like a product label. Default is 1.0.0; we bump it only when the skill's output contract changes. |
| **A versioned registry** | A single official catalogue listing every skill and every version we have registered — several versions of the same skill can exist side by side. |
| **Validation at save time** | When someone creates or edits an agent, the system checks every tool reference: unknown skill, wrong version or a malformed entry is **rejected immediately with a clear error** — bad configurations never get stored. |
| **Normalisation** | A plain name like `risk_assessment` is stored as the explicit pin `risk_assessment@1.0.0`, so what was *approved* is written down exactly. |
| **Safe resolution at run time** | When an agent runs, its pins are resolved to the exact registered skill version. A major-version pin (e.g. `@1`) picks up safe improvements within the same major version. |

**Why this matters to a recruiter or a compliance officer:**  
It means **change is controlled**. Nobody's agent changes behaviour without a deliberate, recorded, validated update — which is precisely what regulated industries require.

---

## How It All Comes Together

```
An agent is created
    → its skills are pinned (name@version), validated against the official catalogue
    → saved to the database

The agent runs
    → the executor masks any patient identities in the input
    → the pinned skill versions are looked up in the catalogue
    → the AI brain + skills do the work — the brain only ever sees anonymous text
    → the answer is restored and returned

We improve a skill
    → it is published as a NEW version in the catalogue
    → existing agents keep their pinned version until someone deliberately upgrades them
```

**One paragraph to remember:**  
Phase 6 gave AgentForge *hands* (skills for finance, healthcare and general tasks), *a memory with version control* (agents pin to exact skill versions so behaviour never changes by surprise), and *a privacy shield* (patient identities are masked before any outside AI sees them and restored afterwards, automatically). The result: an agent platform that is not just powerful, but **safe enough for regulated industries** — which was the entire point of Phase 6.

---

## Questions You Might Be Asked (and short answers)

**"Why not just tell the AI to ignore patient details?"**  
Because instructions can be ignored or misunderstood. Our masking removes the details *before* the text leaves the system — the AI literally cannot leak what it never receives.

**"What stops skills from changing underneath an approved agent?"**  
Version pins. Each agent records the exact skill version it uses; our improved skills ship as new versions, and upgrades are deliberate and validated.

**"Does the privacy map get stored anywhere?"**  
No. It lives only in memory for the duration of one run and is never logged or persisted — there is nothing to compromise later.

**"How much of this is tested?"**  
Every piece has automated tests: masking and restoring, each finance/healthcare/general skill, version-pin validation at save time, rejection of bad configurations, and the executor resolving pins correctly. The full suite runs on every change.