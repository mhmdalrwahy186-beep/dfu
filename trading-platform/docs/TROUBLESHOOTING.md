# Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Header shows **UNAVAILABLE DATA**; watchlist prices "Unavailable" | Market data provider unreachable (network policy, DNS, regional block) or rate-limited | Check `System health → last error`; `curl https://api.binance.com/api/v3/ping` from the server; allow outbound HTTPS to `api.binance.com`, `fapi.binance.com`, `stream.binance.com:9443`; wait out HTTP 429/418 back-off. The system deliberately does not substitute data. |
| `WS off` in header | WebSocket not reachable | Production: ensure the proxy routes `/ws` to the backend. Dev: set `NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws` **before** `npm run build/dev`. |
| No trades ever happen | Expected until prerequisites are met | Check a proposal's report: typical blockers are agent 14 (no active validated strategy), agent 11 (no calendar source), agent 10 (regime incompatible), risk checks. "No trade" is a valid outcome. |
| Agent 11 always ABSTAIN | No economic calendar source | Set `ECONOMIC_CALENDAR_URL` or add official events in Intelligence → Economic calendar. |
| Agent 14 rejects "has not passed validation" | No active strategy version | Backtesting → Run validation pipeline on real data → if criteria pass, admin clicks **Approve & activate**. |
| Validation always fails | Strategy has no robust edge on that data / costs | Expected outcome on many datasets (and always on SIMULATED random-walk data). Do not lower the criteria to force trading. |
| Agent 04/05/08 shows ERROR | Integration configured but failing (bad token, access tier, quota, network) | Fix the credential/network or remove the configuration (the agent then returns to *excluded: not configured*). |
| "Kill switch active" banner after restart | Auto-safety trigger or manual stop (state persists across restarts) | Read the reason in Risk Center → events; resolve the cause; an admin resumes with `RESUME TRADING`. |
| Kill switch activated: "balances cannot be reconciled" | Ledger mismatch (manual DB edits, partial restore) | Investigate `orders`/`positions`; if starting over, use Trade History → Paper reset (paper only). |
| Login returns 423 | 5 failed attempts | Wait 15 minutes. |
| 403 "CSRF validation failed" | Missing/stale `X-CSRF-Token` | Sign in again; programmatic clients send the `aegis_csrf` cookie value as the header, or use a Bearer token. |
| Backend exits: "Insecure production configuration" | Default/missing secrets with `ENVIRONMENT=production` | Set `SECRET_KEY`, `CREDENTIALS_ENCRYPTION_KEY`, `COOKIE_SECURE=true`. |
| "credential could not be decrypted" | `CREDENTIALS_ENCRYPTION_KEY` changed | Restore the old key or re-enter broker credentials. |
| AI features return ERROR "spending limit reached" | Daily/monthly AI budget exhausted | Raise `AI_DAILY_BUDGET_USD`/`AI_MONTHLY_BUDGET_USD` or wait; affected agents fail closed. |
| Frontend build: dependency audit failure | New advisory published | `npm audit`, upgrade the package, rebuild. |
| `alembic upgrade` fails on existing dev DB created by `create_all` | Tables exist without version row | For a fresh DB run migrations first; for a dev SQLite DB delete it or `alembic stamp head`. |
| Charts empty after rebuild | Old Next.js server still serving stale chunks | Stop all `next-server` processes, then start again. |
