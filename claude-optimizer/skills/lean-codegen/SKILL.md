---
name: lean-codegen
description: Write new code efficiently by reusing what exists and producing the smallest correct change. Use when implementing a feature, endpoint, component, script or function.
---
# Lean code generation

1. **Search before writing**: Grep for similar functions, components, utils, types and tests. Reuse or extend them; never create a parallel version.
2. **Match conventions** of the nearest similar file (naming, error handling, imports, test style). Read one example, not many.
3. **Smallest correct change**: add only what the request needs; no speculative options, abstractions or unrequested files.
4. **Write it once**: decide the design before editing so you don't rewrite. Use Edit for existing files; Write only for genuinely new files.
5. **Test proportionally**: add or update tests next to existing ones; run only those tests.
6. **Report**: files changed and one line each on why. Don't echo the code back.

Boilerplate with no project context (regex, one-off script, data conversion) can be drafted locally for free with `ccask "<request>"` (Ollama) and then checked here.
