# Security

## Controls

| Area | Implementation |
|---|---|
| Passwords | bcrypt (cost 12); ≥12 chars with letters and digits, ≤72 bytes |
| Sessions | HS256-signed tokens in HttpOnly, SameSite=Strict cookies (Secure in production), 60-min expiry, server-side revocation via `session_version` (logout, password change) |
| CSRF | double-submit token on every cookie-authenticated mutation |
| MFA | TOTP (RFC 6238); secret encrypted at rest; required to resume trading when enabled |
| Brute force | per-IP login rate limit; account lockout after 5 failures for 15 minutes; failed logins audited |
| RBAC | viewer / trader / admin enforced on every endpoint; only stopping trading is open to all roles |
| Credentials | broker keys Fernet-encrypted; never returned (masked hint only); trading keys with withdrawal/transfer/margin permissions are refused |
| Secrets | environment / secret manager only; `/api/settings` exposes booleans; production startup refuses default secrets; `.env` git-ignored |
| Transport | HTTPS via Caddy (HSTS), CSP, X-Frame-Options DENY, nosniff, no-referrer, `Cache-Control: no-store` on API |
| Input validation | Pydantic schemas on all bodies; symbols/usernames regex-validated; SQLAlchemy parameterised queries (no string SQL) |
| XSS | React escaping; external text sanitized server-side (HTML/control chars stripped); links restricted to http(s) with `rel="noopener noreferrer nofollow"` |
| CSV export | spreadsheet formula injection neutralised |
| Rate limiting | per-IP API limit (default 240/min) |
| Audit | logins, failures, config/risk/policy/agent changes, kill switch, exports, broker changes, strategy activation |
| Dependencies | `pip-audit` and `npm audit` in CI; currently no known vulnerabilities |
| Containers | non-root users, only the proxy publishes ports, DB on an internal network |

## AI / agent isolation

- Agents receive read-only data structures. They have no access to the database session,
  broker credentials, shell, filesystem or network tools.
- Orders are created only by the deterministic execution engine, only for proposals with a
  persisted TRADE consensus, and only after re-validation (kill switch, expiry, version hash,
  fresh price drift).
- LLM calls send sanitized, delimited untrusted content and must return schema-valid JSON;
  outputs can add objections only.
- Prompt-injection patterns (English and Arabic) in tweets/articles are flagged; the
  Manipulation agent and Critical Review treat them as risk signals.

## Threat model highlights

| Threat | Mitigation |
|---|---|
| Fake/impersonated announcements | impersonation detection (edit distance vs. watchlist), independent-source verification, unverified material info blocks trades |
| Coordinated hype / pump-and-dump | coordination clustering, pump/wash/spoofing heuristics, manipulation veto |
| Instruction injection in content | sanitizer + detection + delimiters; LLMs cannot act |
| Replay / duplicate orders | unique client order IDs per proposal version; DB unique constraint |
| Tampering with approved proposals | SHA-256 version hash recomputed before execution |
| Runaway losses | per-trade risk cap, daily-loss and drawdown auto kill switch, no leverage/borrowing, no martingale/averaging down |
| Stale/failed data | staleness checks; UNAVAILABLE mode blocks trading; no fabricated substitutes |

## Recommendations for operators

Enable MFA for all admins, restrict who holds the admin role, keep the server patched, store
backups encrypted off-host, rotate `SECRET_KEY` and API keys periodically, and use exchange
API keys restricted to trading (and IP-allowlisted) once a live adapter exists.
