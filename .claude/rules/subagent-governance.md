# Subagent governance

Use subagents selectively, not by default.

A subagent is justified when:
- the task is read-only research or auditing that would otherwise flood the
  main context;
- a bounded specialist review can run independently; or
- a large log/test output can be analyzed separately and summarized.

Choose the least expensive suitable model. The included cost and cache auditors
use Haiku and read-only tools. Keep their scope narrow and ask for concise
findings with file/line references.

Do not delegate:
- trivial edits or simple questions;
- tightly coupled implementation that needs constant shared context;
- tasks where setup and handoff cost more than doing the work directly.

Do not run multiple agents on overlapping files or ask multiple agents to solve
the same problem. Do not use agent teams for routine work.