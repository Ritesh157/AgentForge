# Balanced cost governance

## Model selection
- Use the project default (`sonnet`) for normal implementation, code changes,
  debugging, and review.
- Use `haiku` for narrow, read-only tasks: locating symbols, summarizing a
  bounded file set, extracting test failures, or checking a small diff.
- Escalate to `opus` only when the task has substantial architectural ambiguity,
  difficult multi-step reasoning, a high-impact security decision, or repeated
  failure with a less expensive model. State the reason briefly.
- Do not change models repeatedly within one task without a concrete benefit.

## Scope and tools
- Identify the relevant files before reading. Prefer `Glob`/`Grep` and focused
  `Read` ranges over repository-wide dumps.
- Do not run broad scans (`find` over the whole repository, full recursive
  listings, complete lockfiles, huge logs) unless the task requires them.
- Prefer concise commands and filtered output. For tests, show failures and
  summaries rather than dumping all successful output.
- Do not repeat a tool call when its result is already current and available.
- Avoid speculative research, repeated planning, and unnecessary status narration.

## Delegation
- Do not create a subagent for a one-file, obvious, low-risk change.
- Use one read-only subagent for noisy exploration, a focused audit, or a large
  log/test-output analysis when its isolated context will prevent flooding the
  main conversation.
- Avoid parallel subagents unless tasks are independent and the time/context
  benefit is clear. Never launch an agent team for routine implementation.
- Give each subagent a narrow question, bounded file scope, and a requested
  concise output. Do not ask it to reproduce large source files.
- Remember that subagents consume their own tokens; delegation is not free.

## Quality floor
- Cost optimization must never override AgentForge security/privacy rules,
  ownership checks, audit logging, data integrity, or required tests.
- Do not skip a necessary test, migration check, security check, or review merely
  to reduce usage.
- For complex or cross-layer work, plan first; implement incrementally; verify
  each meaningful slice.