---
name: project-map
description: Produce a compact map of an unfamiliar project (stack, entry points, structure, build/test commands). Use when starting work in a new repository or when the user asks how a project is organized.
context: fork
agent: project-analyst
---
# Project map

Analyze the current repository cheaply and return a map of at most 40 lines:

1. Read manifests only: package.json / pyproject.toml / *.csproj / go.mod / Cargo.toml, plus README headings. Use `git ls-files | head -200` or Glob with excludes; never walk node_modules, build output or caches.
2. Identify: languages and frameworks; entry points; top-level folders and their purpose (one line each); build, run, lint and test commands; config and env files (names only, never values); external services.
3. Output sections: Stack, Layout, Commands, Key files, Risks/unknowns.
4. Offer to save the Commands and Key files sections into the project CLAUDE.md so future sessions skip this analysis.
