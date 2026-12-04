---
name: lean-review
description: Review a diff or changed files for bugs, regressions and maintainability, reporting only actionable findings. Use when the user asks to review changes, a PR, a branch or specific files.
---
# Lean code review

1. Get the diff only: `git diff --stat` then `git diff <base>...HEAD -- <paths>`. Do not read unchanged files unless a finding depends on them.
2. Check, in order: correctness and edge cases; error handling; security (input validation, authz, secrets, injection); concurrency/async; performance on hot paths; tests covering the change; duplication of existing helpers.
3. Report only real, actionable findings, most severe first:
   `[severity] file:line - problem - suggested fix (one line)`
   Severity: critical / major / minor. Skip style nits unless they hide bugs.
4. End with a one-line verdict. No praise, no summary of what the code does.

For a large diff, hand it to the `reviewer` subagent and relay its findings.
