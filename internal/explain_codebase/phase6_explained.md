# Phase 6: Domain Skills & Privacy Shield — Teaching the Agents Real Jobs
## 🏗️ AgentForge Enterprise AI Agent Builder
### "From Generic Agents to Specialists You Can Trust with Sensitive Data"

---

## What You Already Know

**Phase 3** gave us the engine — the agent executor that actually *runs* AI agents.

**Phase 4** gave us the control panel — the APIs to create, deploy, run and monitor agents.

**Phase 5** gave us the recipe book — ready-made agent templates so users pick a recipe instead of cooking from scratch.

By the end of Phase 5, a user could pick a template and instantly create an agent. But here's the honest question a recruiter (or a cautious hospital) would ask:

> *"What can this agent actually DO? And if I send it patient data, is it safe?"*

Phase 6 answers both questions. We built two things:

1. **Domain Skills** — a toolkit of ready-made *specialist abilities* the agents can use (finance skills, healthcare skills, and general-purpose skills).
2. **The PHI Masking Pipeline** — a privacy shield that automatically hides patient identities before any data leaves our system.

**One-line summary:** Phase 6 turns generic chat-bots into trained professionals, and locks the patient files before they leave the room.

---

## Part 1: What Is a "Skill"?

Think of a hiring manager assembling a team.

An **agent** is the employee. The **LLM** (the AI model) is the employee's brain — smart, but general. A **skill** is a *specific professional ability* the employee is trained in.

A brain alone can chat. But give it the `drug_interaction_check` skill, and it becomes a careful pharmacy assistant. Give it `portfolio_analysis`, and it becomes an investment analyst. The brain is the same — the *training* is what makes it useful.

Three rules make our skills trustworthy:

- **They are calculators, not storytellers.** Every skill is *deterministic*: the same input always gives exactly the same output. No randomness, no mood, no hallucination inside a skill. The creative language is left to the AI brain *on top of* the skill's solid facts.
- **They are self-contained.** Skills never phone home. No network calls, no API keys inside skill code. They receive data, analyse it, and hand back a structured result.
- **They assume everyone is innocent until privacy says otherwise.** Every skill automatically passes its input through the privacy shield first (more on that below).

**Real-world analogy:** A hospital has doctors (the brains) plus certified equipment — ECG machines, X-ray readers, blood analyzers (the skills). The doctor interprets; the machine measures precisely. Our skills are the certified equipment.

---

## Part 2: The Eleven Skills

Phase 6 delivered **eleven skills** in three families. Every one takes structured input and returns structured output — a clean list of findings the agent's AI can then explain in plain language.

### The Finance Family (4 skills)

| Skill | What it does |
|---|---|
| **Portfolio Analysis** | Looks at an investment portfolio: how the money is spread across assets, how concentrated it is (too many eggs in one basket?), and how it performed. |
| **Risk Assessment** | Rates the risk exposure — market risk, credit risk, liquidity — with clear risk ratings. |
| **Financial Reporting** | Takes raw numbers and builds a properly structured financial report. |
| **Market Research** | Summarises market trends, sentiment and overview from supplied research data. |

### The Healthcare Family (3 skills)

| Skill | What it does |
|---|---|
| **Clinical Summarisation** | Turns a long, messy clinical note into a clean, structured summary — complaint, history, examination, medications, plan. |
| **Drug Interaction Check** | Checks a medication list for dangerous drug-drug interactions and drug-allergy conflicts. A genuine patient-safety feature. |
| **Diagnostic Assist** | From symptoms and vitals, suggests possible causes, flags red-flag warnings, and rates urgency. |

One design choice here matters to any board with a medical background: the Diagnostic Assist output **always carries a "not a diagnosis" disclaimer**. The skill *supports* a clinician's reasoning — it never replaces it. We build software that assists humans in high-stakes decisions, not software that impersonates them.

### The General Family (4 skills)

These work for *any* agent, whatever its domain:

| Skill | What it does |
|---|---|
| **Document Q&A** | Answers a question about a document the agent was given. |
| **Data Extraction** | Pulls structured fields (dates, amounts, names-as-data) out of unstructured text — like reading a form and filling a spreadsheet. |
| **Report Generation** | Assembles a neatly formatted report from the pieces it's given. |
| **Web Search Ranking** | Ranks and filters search results that were already fetched. It never makes live internet calls from skill code — that's a deliberate safety boundary. |

---

## Part 3: The Skill Registry — The Certified Directory

With eleven skills in the building, how does an agent say *"I use the Drug Interaction Check skill"*?

Enter the **Skill Registry** — think of it as a *certified directory of trainers*, where every skill also carries a **version number**, like `drug_interaction@1.0.0`.

Why version numbers? Imagine a bank that changes its loan-calculation rules. Every calculator built on the *old* rules must keep working exactly as before — even after the new rules ship. Our registry allows **several versions of the same skill to live side by side**, and each agent *pins* to the version it was configured with:

- `portfolio_analysis` — "use whatever current version is certified" (stored as the exact version at creation time).
- `portfolio_analysis@1.0.0` — "I need *exactly* this version, never change it under me."
- `portfolio_analysis@1` — "any version starting with 1 is fine, but never jump to version 2."

This is called **pinning**, and it's the same practice professional software teams use for every dependency. It means an update to a skill can never silently break an agent that's in production. If an agent asks for a version that doesn't exist, the system refuses clearly — it never guesses.

---

## Part 4: The Privacy Shield — PHI Masking

This is the piece that turns a good project into a *deployable* project, especially in Indian healthcare.

**The problem:** Patient data — names, phone numbers, email addresses, Aadhaar numbers, hospital record numbers — is called **PHI** (Protected Health Information). Indian law (the DPDP Act 2025) and hospital policy say: *identifiable patient data must not leave your system carelessly* — and our AI model runs on external servers (OpenAI). So before any text is sent to the AI, the identities must be hidden.

**Our solution:** a two-step **mask-and-restore** pipeline that runs automatically on every agent execution:

**Step 1 — Mask (before the AI call):**
The system scans the input and replaces every personal identifier with a coded token:

> *"Priya Sharma at +91 9876543210, Aadhaar 1234 5678 9012, reports chest pain."*

becomes

> *"[[NAME_1]] at [[PHONE_1]], Aadhaar [[AADHAAR_1]], reports chest pain."*

What gets caught: **names, phone numbers (Indian and international), email addresses, Aadhaar numbers, ABHA health IDs, PAN card numbers, and hospital MRN codes**. The AI receives only the coded version — it can do its medical reasoning on *"patient reports chest pain"* without ever knowing *who* the patient is.

**Step 2 — Restore (after the AI call):**
The system keeps a private key for that single run: `[[NAME_1]]` = Priya Sharma. When the AI's answer comes back with coded tokens, the system swaps them back, so the *user* sees a proper answer with real names — but the *outside world* never saw them.

Three guarantees make this safe:

- **The key never leaves memory.** The token-to-name mapping exists only for the duration of one run. It is never written to disk and never appears in logs — even the system's own summary of a masking result deliberately refuses to show the key.
- **It is layered — defence in depth.** The shield runs in three places: at the agent executor (before every OpenAI call), at the base of every skill (before every skill runs — even finance skills, which should never see patient data), and again on healthcare skills' *outputs*, so a structured result can't smuggle a name out either. One leak? The other two layers catch it.
- **It is honest about limits.** Free-text name detection covers common Indian name patterns; structured identifiers (Aadhaar, PAN, phone, email) are always caught by their exact formats. We document the limitation rather than pretend it away — and the healthcare skills send structured fields, which are masked with certainty.

**Real-world analogy:** It's the redaction pen used on court documents. The judge, lawyers and public see *"the accused"* and *"Witness A"* — everyone who *needs* the case can follow it perfectly, but nobody outside learns who anyone is. The unredacted original exists only in the court's sealed file — our equivalent is the run's in-memory key.

---

## Part 5: How It All Fits Together — One Patient Case

Let's watch a complete run, in plain words:

1. **A clinic** creates a healthcare agent from a library template (Phase 5). The template says: use the Clinical Summarisation, Drug Interaction Check, and Diagnostic Assist skills, pinned at version 1.0.0.
2. **A doctor submits** a case: a clinical note containing the patient's name, phone number and medical history.
3. **The executor raises the privacy shield first** — name becomes `[[NAME_1]]`, phone becomes `[[PHONE_1]]`. Only the coded text moves forward.
4. **The skills do their precise work** — the summary skill structures the note, the interaction skill checks the medication list, the diagnostic skill flags possible causes and urgency levels. All structured, all reproducible, and any identifier that slipped in is scrubbed on the way out too.
5. **The AI brain writes the final answer** in clear language, reasoning over the skills' structured findings — using only coded identifiers.
6. **The shield lowers** — coded tokens are restored to real names, and the doctor sees a proper, readable report.
7. **The run is recorded** in the agent log (Phase 4) — and the log contains only coded text. No identifier ever reaches a log file.

At no point in this story does an identifiable patient detail leave the building. That is not a promise on a slide — it is enforced in code, at three separate layers, and it is what Phase 6 is really about.

---

## Phase 6 at a Glance

| Piece | What it is | Why it matters |
|---|---|---|
| **Finance skills (4)** | Portfolio, risk, reporting, market research | Agents that do real analyst work, reproducibly |
| **Healthcare skills (3)** | Summarisation, drug checks, diagnostic assist | Real patient-safety value, with clinician-first guardrails |
| **General skills (4)** | Doc Q&A, extraction, reports, search ranking | Reusable abilities for any domain |
| **Skill registry** | Versioned, pinning directory of skills | Updates can never silently break live agents |
| **PHI masking** | Mask → run → restore, three layers deep | Legally compliant privacy for Indian healthcare data |
| **Tests** | Dedicated suites for every skill family + masking | Every claim above is verified by automated tests |

---

## What Phase 6 Proves

Phase 5 proved our platform is *convenient* — anyone can build an agent in one click.

Phase 6 proves it is *credible*:

- **Depth:** the agents don't just chat — they perform precise, testable, domain-specific work.
- **Stability:** version pinning means production agents never break when skills evolve.
- **Responsibility:** privacy is built into the architecture — masked by default, layered, logged safely — aligned with India's DPDP Act 2025 from day one, not bolted on later.

In short: Phase 5 made agents *easy to create*. Phase 6 made agents *worth trusting* — with your money, your patients, and your compliance obligations.

**What's next:** Phase 7 puts a friendly Streamlit front door on all of this, so a non-technical user can walk through the same flow with a mouse instead of code.