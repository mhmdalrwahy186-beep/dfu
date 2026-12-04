---
name: security-audit
description: Targeted security review of code or changes (injection, authz, secrets, unsafe deserialization, dependency risk). Use when the user asks for a security check, before a release, or when code handles auth, input, files, payments or secrets.
---
# Security audit

Scope first: the diff (`git diff`) or the files the user names. Expand only along data flow from untrusted input.

Check:
- Injection: SQL/NoSQL, shell, path traversal, template, XSS, SSRF, open redirects.
- AuthN/AuthZ: missing checks, IDOR, role checks on the client only, insecure session/JWT handling.
- Secrets: hard-coded keys or tokens, secrets logged or returned to clients, `.env` committed. Never print secret values; cite file:line only.
- Data: unsafe deserialization, mass assignment, missing validation, sensitive data in URLs or logs.
- Config: CORS `*` with credentials, disabled TLS verification, debug mode, permissive RLS/storage rules.
- Dependencies: run the ecosystem's audit (`npm audit --omit=dev`, `pip-audit`) only if available; report high/critical only.

Report: `[critical|high|medium] file:line - issue - fix`. No theoretical findings without a concrete path from input to sink.
For large scopes delegate to the `security-auditor` subagent.
