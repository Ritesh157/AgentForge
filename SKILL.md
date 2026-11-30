# AgentForge — Agent Skills & Domain Knowledge

Reference for the domain-specific capabilities, tools, and knowledge built into AgentForge agents.

This document defines the domain-specific skills available to agents created through AgentForge. It is a product-level reference, not a Claude Code development skill.

## Finance Domain Skills

| Skill | Description | Key Tools |
|---|---|---|
| `portfolio_analysis` | Analyze investment portfolios, compute risk metrics | Yahoo Finance, Alpha Vantage |
| `financial_reporting` | Generate P&L, balance sheet, cash-flow summaries | SEC EDGAR, internal DB |
| `risk_assessment` | Credit risk, market risk, VaR calculations | QuantLib, custom models |
| `regulatory_compliance` | SEBI, RBI rule checks; flag non-compliant transactions | Regulatory rule DB |
| `market_research` | Sector analysis, competitor benchmarking | Web search, news APIs |

## Healthcare Domain Skills

| Skill | Description | Key Tools |
|---|---|---|
| `clinical_summarization` | Summarize patient records, discharge notes | NLP pipeline (PHI-masked) |
| `drug_interaction_check` | Flag potential drug-drug interactions | DrugBank, OpenFDA |
| `diagnostic_assist` | Differential diagnosis support (non-prescriptive) | Medical knowledge base |
| `compliance_audit` | DPDP Act / HIPAA-style compliance checks on data handling | Custom rule engine |
| `appointment_scheduling` | Manage patient appointments and reminders | Calendar APIs |

## General / Cross-Domain Skills

| Skill | Description |
|---|---|
| `document_qa` | Answer questions over uploaded PDFs / documents |
| `data_extraction` | Extract structured data from unstructured text |
| `report_generation` | Generate formatted reports from agent outputs |
| `web_search` | Search and summarize web content |
| `code_interpreter` | Execute Python code for data analysis |

## PHI Masking (Required for Healthcare Agents)

All healthcare agents must route input through the PHI masking pipeline before any LLM call:

```
Raw Input → PHI Masker → Masked Input → LLM → Response → PHI Restorer (if needed) → Output
```

Entities masked: patient name, DOB, address, phone, email, MRN, Aadhaar, PAN.

## Agent Configuration Schema

```json
{
  "llm_params": {
    "model": "gpt-4o",
    "temperature": 0.2,
    "max_tokens": 4096
  },
  "tools": ["portfolio_analysis", "market_research"],
  "crewai_config": {
    "process": "sequential",
    "verbose": false,
    "memory": false
  }
}
```

## Adding a Custom Skill

1. Implement the skill as a LangChain `BaseTool` subclass in `app/skills/<domain>/`
2. Register it in `app/skills/__init__.py`
3. Add an entry to the `AgentLibrary` template registry
4. Write tests in `tests/skills/`
5. Document it in this file under the appropriate domain section

## Skill Versioning

Skills are versioned independently. Breaking changes bump the major version (`v2.portfolio_analysis`). Agents pin to a skill version in their `AgentConfig.tools` list.
