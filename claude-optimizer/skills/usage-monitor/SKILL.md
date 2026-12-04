---
name: usage-monitor
description: Explain and reduce Claude Code usage. Use when the user asks about usage, limits, credits, cost, tokens spent, or why limits are reached quickly.
---
# Usage monitor

1. Point to the authoritative sources first:
   - `/usage` - plan limits and reset times (subscription).
   - `/context` - what fills the current context window.
   - `/cost` - token cost of this session (API billing).
2. For history, tell the user to run `ccu` (local log summary by day, model and project) in a terminal. It reads `~/.claude/projects/*.jsonl` locally and sends nothing anywhere.
3. Diagnose the top drains, in order of typical impact:
   - Opus used for routine work -> default to Sonnet, `/model opus` only for hard problems.
   - Very long sessions -> `/clear` between tasks, `/compact` within tasks.
   - Large CLAUDE.md files or many MCP servers -> trim; disable unused servers with `/mcp`.
   - Reading big/generated files and full test logs -> deny rules + `test-runner` subagent.
   - High effort on simple tasks -> `/effort low` or `medium`.
4. Give at most 5 concrete recommendations tied to what the logs show.
