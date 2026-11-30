---
name: cost-analysis
description: Review a Claude Code session, task plan, or repository workflow for avoidable token and context costs while preserving engineering quality. Use when asked to audit or improve Claude Code cost efficiency.
---

# Cost analysis workflow

1. Clarify whether the user is asking about a single task, a session, or the
   project's recurring workflow.
2. Inspect only relevant evidence. For a live session, suggest `/usage` and
   `/context`; do not invent token totals or dollar savings.
3. Identify cost drivers:
   - model choice and effort level;
   - oversized or repeated file reads;
   - verbose shell/test/log output;
   - stale context across unrelated tasks;
   - unnecessary subagents, parallel work, or agent teams;
   - repeated planning/tool calls and broad repository scans;
   - avoidable changes to stable instructions.
4. Separate measured facts from hypotheses. Give evidence and confidence.
5. Recommend the smallest changes with the best cost/quality trade-off.
6. Preserve AgentForge's security, privacy, audit, and test requirements.
7. Report:
   - Observed issue
   - Evidence
   - Recommended change
   - Expected impact (qualitative unless measured)
   - Quality or safety trade-off

Never claim a precise percentage or dollar saving without comparable usage data.