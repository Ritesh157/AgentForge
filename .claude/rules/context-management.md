# Context management

- Start with a precise task statement and acceptance criteria.
- Search for the relevant implementation and tests before reading files.
- Read only the code and context needed for the current change.
- Summarize long command output; filter logs to errors, warnings, and relevant
  surrounding lines.
- Keep unrelated feature work out of the current session.
- Use `/clear` when switching to unrelated work. Use `/compact` when the task
  remains relevant and the conversation contains useful decisions that should
  be retained.
- When compacting, preserve: requirements, files changed, decisions, test
  results, unresolved risks, and the next concrete step.
- Do not paste full files into the conversation when a path and focused excerpt
  will do.
- Avoid repeatedly loading generated files, build artifacts, virtual
  environments, caches, node_modules, or large data files unless required.
- For AgentForge, do not load real patient data. Use synthetic fixtures only.
