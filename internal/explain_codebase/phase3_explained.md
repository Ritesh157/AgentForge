# Phase 3 Explained — Agent Orchestration Layer

> **For non-technical readers** (interview board, stakeholders, product owners)  
> *No code needed to understand this — just the ideas and why they matter.*

---

## What is Phase 3?

Phase 3 builds the **engine room** of AgentForge — the parts that actually **run** an AI agent.

Think of it like this: Phase 1 defined **what** our data looks like (tables, models). Phase 2 built the **doors and locks** (login, roles, permissions). Phase 3 is the **factory floor** where the actual work happens: when a user says *"run my agent"*, Phase 3 is what makes it go.

---

## The Big Picture — How an Agent Runs

```
User request → FastAPI receives it → AgentExecutor → CrewAI (the team) → OpenAI (the brain)
                                                    ↑
                                            LangChain Tools (the skills)
                                                    ↑
                                            OpenAIClient (the single API key)
```

In simple words:

1. **User** sends a question or task to the system.
2. **FastAPI** (the web server) receives it and hands it to **AgentExecutor**.
3. **AgentExecutor** sets up a small "team" of AI workers using **CrewAI**.
4. Each worker has a **brain** (OpenAI's GPT) and some **skills** (tools).
5. The team works together, and the **answer** comes back to the user.

Phase 3 builds all four pieces in this chain.

---

## The Four Building Blocks

### 1. AgentExecutor — The Conductor

**File:** `app/services/agent_executor.py`

**What it does:**  
AgentExecutor is the middleman between your web app and the AI framework. It doesn't do the AI thinking itself — it *orchestrates* it.

**The analogy:**  
Think of a movie director. The director doesn't write the script, operate the camera, or act in the scenes. But without the director, none of that happens in the right order. AgentExecutor is that director.

**Why we built it this way:**

| Design choice | Why it matters |
|---|---|
| **Abstract base class** (`BaseAgentExecutor`) | Defines a clear contract: "any executor must have a `run()` method." This means if CrewAI changes or we switch to another framework, we swap out one class and everything else stays the same. |
| **`AgentExecutor`** (real) | The production version that talks to CrewAI to run actual AI agents. |
| **`MockAgentExecutor`** (fake) | Returns canned answers for tests. No network, no API calls — just instant results. This lets us test the rest of the system without paying for OpenAI calls or waiting for responses. |
| **`FakeAgentExecutor`** (real CrewAI, fake LLM) | Uses the real CrewAI framework but patches the LLM so it returns pre-written answers. This tests that CrewAI integration actually works, without hitting the real OpenAI API. |
| **`load_config()`** helper | Converts a raw config dictionary into Python's `TypedDict` format. CrewAI expects types — this helper handles the conversion so the rest of the code doesn't have to. |

**Key property:** The executor is **framework-agnostic**. We could swap CrewAI for another framework and only change this one file.

---

### 2. CrewAI Integration — The Team of Agents

**File:** `app/services/agent_executor.py` (inside `AgentExecutor.run()`)

**What it does:**  
CrewAI lets us create a "crew" — a small team of AI agents, each with a role (like "Analyst", "Reviewer", "Writer"), working together on a task.

**The analogy:**  
Imagine a newsroom. You have a reporter who gathers facts, an editor who checks them, and a writer who produces the final article. CrewAI lets us set up exactly this kind of workflow for AI.

**How it works in our code:**

- Each **role** from the config becomes one CrewAI agent.
- The agent gets a `role` ("Financial Analyst"), a `goal` ("Analyse market data"), and a `backstory` ("You are a senior financial analyst with 15 years of experience...").
- The `llm_params` from config decide which OpenAI model to use and how creative the output should be (`temperature` controls creativity: 0 = strict, 1 = very creative).
- The agents are assembled into a **Crew** that runs the task **sequentially** (one after another).
- The final output is extracted and returned to the user.

**Why this is important:**  
Instead of one AI doing everything, we get a team that can specialise. A finance agent might have a "data analyst" role and a "risk assessor" role working together — each focused on its own job.

---

### 3. LangChain Tool Scaffolding — The Skills

**Files:** `app/tools/base_tool.py`, `app/tools/registry.py`

**What it does:**  
Tools are the **skills** that agents can use. A tool might be "look up stock prices", "calculate risk metrics", or "search medical databases". This scaffolding defines how tools are created, registered, and found.

**The analogy:**  
If the agent is a worker, tools are the tools on their workbench — a calculator, a reference book, a search engine. Without tools, the agent can only talk. With tools, it can *do* things.

**Two pieces:**

**`AgentForgeBaseTool`** (the tool template):  
Every tool in AgentForge is a subclass of this. It adds AgentForge-specific features on top of LangChain's standard tool:

- **`domain`** — which area this tool belongs to (finance, healthcare, general). This lets us give different tools to agents in different domains.
- **`tags`** — keywords for filtering and searching. Need all "risk" tools? Search by tag.
- **Logging** — every tool call is logged with its name and input (truncated to 200 characters). This is important for audit trails.

**`ToolRegistry`** (the tool phonebook):  
A central directory of all available tools. When an agent needs a tool, the executor asks the registry: *"give me the 'portfolio_analysis' tool"* and the registry hands it over.

- **`register()`** — adds a tool class to the phonebook.
- **`get()`** — creates a fresh instance of a tool by name.
- **`list_tools()`** — shows all available tool names.
- **`resolve_tool_names()`** — given a list of names from config, returns actual tool instances. Unknown names are skipped with a warning (graceful degradation).

**Why this is important:**  
Tools are modular. A finance team can add "stock price lookup" without touching the healthcare "drug interaction checker". The registry keeps everything organised and discoverable.

---

### 4. OpenAIClient — The Single API Key

**File:** `app/services/openai_client.py`

**What it does:**  
This is the **security gatekeeper** for how we talk to OpenAI. It ensures that only **one** API key is ever used — the one set by the system administrator — and that no individual agent can provide its own key.

**The analogy:**  
Imagine a company where only the CFO has access to the corporate bank account. Every employee who needs money submits a request to the CFO, who uses the company account. No employee can use their personal card — and no employee can change the company's banking details. That's what OpenAIClient enforces.

**Why this rule exists (and why it's a "hard rule"):**

1. **Security** — If each agent could have its own API key, a malicious user (or a compromised agent) could use their own key and bypass the company's billing controls.
2. **Cost control** — The company pays for one OpenAI subscription. Having one key means one bill, one spending limit, one place to monitor usage.
3. **Compliance** — For healthcare and finance, having a single point of control means we can audit every API call from one place.

**How it works:**

- **`get_llm()`** — creates a ChatOpenAI instance using the global key from the environment variable `OPENAI_API_KEY`. You can specify model, temperature, and max tokens.
- **`sanitize_llm_params()`** — before any config reaches the LLM, this function strips out any attempt to pass a per-agent key (`api_key`, `openai_api_key`, `openai_api_base`). If someone tries, it's silently removed and logged as a warning.
- **`is_configured()`** — checks if the key is set. Used for health checks — if the key is missing, the system can gracefully report that agents can't run instead of crashing.

---

## How All Four Pieces Work Together

Here's the flow in plain English:

```
1. User submits: "Analyse this company's financial risk"
   ↓
2. FastAPI route receives the request, finds the agent, gets its config
   ↓
3. AgentExecutor.run(input, config) is called
   ↓
4a. OpenAIClient.sanitize_llm_params() cleans the config —
    any per-agent API key attempt is removed
   ↓
4b. OpenAIClient.get_llm() creates the brain with the global key
   ↓
4c. ToolRegistry.resolve_tool_names() looks up the tools
    the agent needs (e.g., "risk_assessment", "financial_reporting")
   ↓
5. AgentExecutor assembles the CrewAI team:
    - Role 1: Financial Analyst (with risk_assessment tool)
    - Role 2: Risk Reviewer (with financial_reporting tool)
   ↓
6. The crew runs. Each agent uses its brain (OpenAI) and tools
   to do its part. Results pass from one to the next.
   ↓
7. Final output is returned: "This company has moderate risk..."
```

---

## Why This Architecture is Good (for the interview)

| Strength | What it means |
|---|---|
| **Swappable framework** | We wrapped CrewAI behind `BaseAgentExecutor`. If CrewAI changes or we want to try something else, we swap one class — the rest of the system doesn't care. |
| **Testable without costs** | `MockAgentExecutor` and `FakeAgentExecutor` let us run full tests without paying for OpenAI API calls. Tests are instant and deterministic. |
| **Secure by design** | The single-key rule in `OpenAIClient` prevents per-agent key injection. Sanitization happens before the LLM is created. |
| **Modular skills** | Tools are registered independently. Adding a new finance or healthcare tool doesn't require touching the core executor. |
| **Audit-friendly** | Every tool call is logged. Every agent run goes through a single point (`AgentExecutor`). Easy to trace what happened. |
| **Domain-ready** | The tool system has built-in `domain` and `tags` fields, ready for the finance and healthcare specialisation that comes in Phase 6. |

---

## Testing Strategy

Every component in Phase 3 is covered by automated tests:

- **`AgentExecutor`** — 24 tests covering normal execution, failure handling, config loading, model selection, crew composition, edge cases (empty input, invalid config), and error propagation.
- **`OpenAIClient`** — 14 tests covering key resolution from environment, missing key handling, per-agent key stripping, `get_llm()` default parameters, key caching, and sanitization immutability.
- **`ToolRegistry`** — 17 tests covering registration, lookup, listing, tool name conflicts, invalid tool classes, and resolving lists of tool names.
- **`AgentForgeBaseTool`** — 8 tests covering inheritance, domain/tags assignment, logging, async fallback, and constructor behaviour.

**Total: 136 tests, all passing.** No network calls in any test — everything is mocked.

---

## What Comes Next (Phases 4–9)

Phase 3 is the foundation. Here's how it connects to the rest:

| Phase | What it builds | Depends on Phase 3 |
|---|---|---|
| **Phase 4** | REST API endpoints (CRUD, run, deploy) | Uses `AgentExecutor.run()` in the run endpoint |
| **Phase 5** | Agent library & templates | Templates specify `llm_params` and `tools` that the executor uses |
| **Phase 6** | Domain skills & PHI masking | New tools are registered with `ToolRegistry`; tools use `AgentForgeBaseTool` |
| **Phase 7** | Streamlit UI | The UI calls the Phase 4 API, which calls the Phase 3 executor |
| **Phase 8** | Audit & observability | Logs flow through the executor and tool system |
| **Phase 9** | Integration tests | Tests the full chain: UI → API → Executor → CrewAI → OpenAI |
| **Phase 10** | Deployment | Docker packaging of the whole stack |

---

## Key Takeaways for the Interview

1. **We don't talk to OpenAI directly** — there's always a layer between the user and the LLM. This layer is `OpenAIClient` (key management) + `AgentExecutor` (orchestration).

2. **The framework is swappable** — CrewAI is behind an abstract interface. We could switch to a different agent framework without rewriting the API or UI.

3. **Security is baked in** — Single API key, sanitised params, logged tool calls. This matters for finance and healthcare where compliance is non-negotiable.

4. **Everything is testable without costs** — Mock executors and patched LLMs mean our test suite runs fast and free, regardless of how many API calls the real system makes.

5. **The system is modular** — Tools, executors, and LLM clients are independent pieces that slot together. Adding new capabilities (finance skills, healthcare tools) is a matter of registering new components, not rewriting the core.
