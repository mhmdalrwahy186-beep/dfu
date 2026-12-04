---
name: lean-debug
description: Debug an error, failing test or wrong behaviour with minimal reads and runs. Use when the user reports a bug, stack trace, failing test, crash or unexpected output.
---
# Lean debugging

1. **Reproduce once** with the narrowest command (single test, single request). Capture only the error and the last ~40 lines.
2. **Locate**: take file:line from the stack trace; Grep for the failing symbol. Read only the surrounding function.
3. **Hypothesize** 1-3 causes, ranked. Check the cheapest one first (inputs, null/undefined, async/await, off-by-one, config/env, version mismatch).
4. **Fix minimally** at the root cause, not the symptom. Do not refactor nearby code.
5. **Verify** with the same narrow command, then the closest related tests only.
6. **Report** in <= 5 lines: cause, fix (file:line), how verified.

If two fix attempts fail, stop and summarize findings; suggest escalating to the `debugger` subagent or `/model opus` for this problem only.
