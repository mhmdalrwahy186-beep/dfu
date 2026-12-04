# Global working rules (token-efficient)

## Reading and searching
- Read only files relevant to the task. Search first (Grep/Glob), then read the matching range, not whole files.
- Never scan or read: node_modules, .git, dist, build, out, .next, coverage, caches, virtualenvs, lockfiles, minified or generated files, logs, binaries, large data files, unless the task is about them.
- Do not re-read a file already read this session unless it changed. Do not list directories you have already seen.
- For broad codebase questions, delegate to a read-only subagent and keep only its conclusion.

## Tool use
- Batch independent tool calls in one turn. Skip calls whose result you can already infer.
- Run only the tests that cover the change (single file or test name), not the full suite, unless asked.
- Pipe noisy command output through filters (e.g. `| tail -n 40`, `--quiet`, `--reporter=dot`).

## Editing
- Reuse existing code, helpers and patterns before writing new ones. Never duplicate code that already exists.
- Make targeted edits to the lines that need changing; do not rewrite whole files.
- Keep existing style, naming, and structure. No unrequested refactors, comments, or files.
- Preserve security: no secrets in code or logs, validate input, keep auth checks intact.

## Responses
- Be concise: lead with the result, no restating the request, no recap of unchanged code.
- Show only changed code (diff-sized snippets), not full files.
- Ask one question only when blocked; otherwise choose the conventional default and say so in one line.

## Context
- Prefer `/clear` between unrelated tasks and `/compact <focus>` when a long task continues.
- Model tiers: Haiku for lookups and simple edits, Sonnet for normal development, Opus only for hard design or debugging.
