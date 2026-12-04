---
name: context-manager
description: Manage the conversation context window. Use when the session is long, the user mentions context, compaction or memory, a new unrelated task starts, or before handing work to a fresh session.
---
# Context manager

1. Run `/context` mentally: list what is in context that the remaining work still needs (files, decisions, open TODOs). Everything else is disposable.
2. Choose one action and tell the user the exact command:
   - New unrelated task -> `/clear`.
   - Same task, long history -> `/compact Keep: <files>, <decisions>, <next steps>`.
   - Work must continue later -> write a short `NOTES.md` handoff (goal, decisions, changed files, next steps, commands to verify) and suggest `/clear`.
3. Keep durable project facts (build/test commands, conventions) in the project `CLAUDE.md`, max ~30 lines, so they are not re-discovered each session. Do not duplicate what the global CLAUDE.md already says.
4. Never paste large outputs back into the conversation; summarize to the lines that matter.
