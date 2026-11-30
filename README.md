# AgentForge

**Enterprise AI Agent Builder** — an open-source platform for building, deploying, and managing custom AI agents for domain-specific tasks (finance, healthcare).

## Stack

| Layer | Technology |
|---|---|
| Frontend | Streamlit |
| Backend API | FastAPI (Python) |
| Agent Orchestration | CrewAI |
| Agent Reasoning | LangChain |
| LLM | OpenAI API |
| Database | PostgreSQL via SQLAlchemy |
| Auth | OAuth2 / JWT |
| Deployment | Docker, Kubernetes-ready (AWS or Azure) |

## Architecture

```
Streamlit UI
    │  REST only
FastAPI (auth, business logic, orchestration) ──── PostgreSQL
    │
AgentExecutor (service layer)
    │
CrewAI + LangChain
    │
OpenAI API
```

## Key Features

- **Agent Builder** — UI workflow to create, configure, and deploy agents
- **Agent Library** — Pre-built and user-contributed agent templates
- **User Profiles** — Auth with admin/user RBAC
- **Agent Management** — View, edit, deploy, monitor agents
- **REST API** — Full API access for all operations
- **Domain Specialization** — Finance and healthcare configurations
- **Audit & Logging** — Agent activity and user action logs
- **Open-Source** — Modular, plugin-friendly architecture

## Getting Started

> Application code coming soon.

```bash
# Clone the repo
git clone <repo-url>
cd AgentForge

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Set OPENAI_API_KEY, DATABASE_URL, JWT_SECRET in .env

# Run database migrations
alembic upgrade head

# Start the API
uvicorn app.main:app --reload

# Start the UI (separate terminal)
streamlit run ui/app.py
```

## Compliance

This platform processes healthcare data subject to India's **DPDP Act and Rules 2025**. Synthetic patient data must be used until a formal privacy review approves real data. Patient identifiers are masked before any OpenAI API call.

## License

Open-source. License TBD.
