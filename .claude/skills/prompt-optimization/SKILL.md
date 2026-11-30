---
name: prompt-optimization
description: Optimize Claude Code project instructions and recurring prompts for stable reusable prefixes, concise context, and fewer avoidable cache misses. Use when editing CLAUDE.md, rules, skills, agent prompts, or reviewing caching behavior.
---

# Prompt and cache optimization workflow

1. Identify which instruction content is always loaded and which can be moved
   to an on-demand Skill or path-scoped rule.
2. Keep root project guidance short, durable, and specific to AgentForge.
3. Separate stable content (architecture, hard rules, conventions) from
   volatile content (current task, dates, temporary status, generated output).
4. Remove duplication between `CLAUDE.md`, rules, Skills, and agent prompts.
   Keep one authoritative source for each rule and link to it from short indexes.
5. Preserve exact project constraints:
   - Streamlit communicates with FastAPI using REST only.
   - FastAPI remains stateless.
   - CrewAI stays behind `AgentExecutor`.
   - Synthetic patient data only until privacy approval.
   - Mask patient identifiers before OpenAI calls and exclude them from logs.
   - Never commit secrets.
6. Do not insert timestamps, random values, per-run details, or changing content
   into stable instruction prefixes.
7. Do not add `cache_control` to Claude Code files. Claude Code caching is
   managed by the product; API cache breakpoints belong in API request code.
8. Review the result for correctness and instruction conflicts.
9. Report what moved, what stayed always-on, and any cache-related claims that
   cannot be verified from available usage data.

A good optimization is not simply the shortest prompt. It is the smallest
stable instruction set that still produces correct, secure work.