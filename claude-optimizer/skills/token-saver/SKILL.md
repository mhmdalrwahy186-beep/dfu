---
name: token-saver
description: Cut token use on the current task. Use when the user asks to save tokens, credits or usage, when a task looks large or repetitive, or before a broad search of a big repository.
---
# Token saver

Apply these before and during the task:

1. **Plan the minimum reads.** Name the 1-5 files most likely involved; Grep for symbols instead of opening directories. Read line ranges, not whole files over ~300 lines.
2. **Never read** generated, vendored or bulky paths (node_modules, dist, build, .next, coverage, lockfiles, *.min.*, *.map, logs, data dumps).
3. **Delegate wide searches** to the `scout` subagent (Haiku, read-only) and keep only its file:line answer.
4. **Delegate test runs** to the `test-runner` subagent so long logs never enter this context.
5. **Batch** independent tool calls in one turn; do not re-run a command whose output you already have.
6. **Edit, don't rewrite**: change only the lines needed; never paste whole files back.
7. **Answer short**: result first, changed lines only, no recap.
8. **Pick the cheapest capable model**: Haiku for lookups/renames/boilerplate, Sonnet for features and fixes, Opus only for hard architecture or bugs that Sonnet failed on. Suggest `/model` when the task tier changes.
9. When context passes ~60%, suggest `/compact <what to keep>`; between unrelated tasks suggest `/clear`.
