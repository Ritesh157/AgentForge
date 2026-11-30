# Prompt-prefix stability and caching

Claude Code manages its prompt cache internally. These instructions do not
enable caching or configure API `cache_control` breakpoints. Their purpose is
to avoid needless changes to reusable context and reduce cache misses.

- Keep root `CLAUDE.md`, rules, and agent instructions concise, stable, and
  edited only when durable project guidance changes.
- Put task-specific procedures in Skills, not in always-loaded root guidance.
- Do not append timestamps, random IDs, per-task notes, temporary plans, or
  changing status data to stable instruction files.
- Avoid reordering tools/instructions or rewriting equivalent guidance without
  a functional reason.
- Keep stable project context separate from task-specific details and the
  current user request.
- Do not repeatedly restate large project instructions in prompts; reference the
  existing project rules and provide only the new task-specific requirements.
- Do not assume every cache miss is avoidable. Changes to the conversation,
  model/configuration, tools, or session state may legitimately affect caching.
- Do not add Anthropic API `cache_control` JSON to Claude Code Markdown files or
  settings. That API feature applies to API prompt construction, not as a
  project-level Claude Code cache switch.
- When evaluating caching, use `/usage` where available and compare cache-read
  and cache-write behavior across comparable sessions. Avoid conclusions from
  one short session.