# API reference

- Interactive docs: `/docs` (Swagger UI) · machine-readable: [`openapi.json`](openapi.json) (generated from the code).
- Base path: `/api`. All request and response bodies are JSON and validated with Pydantic.
- WebSocket: `/ws` (cookie-authenticated) streams events: `agent.status`, `agent.decision`,
  `proposal.created`, `consensus.result`, `position.opened`, `position.closed`, `order`,
  `execution.refused`, `killswitch`, `notification`, `health`, `scan.completed`, `shadow.resolved`.

## Authentication

`POST /api/auth/login` `{email, password, mfa_code?}` sets two cookies:

| Cookie | Purpose |
|---|---|
| `aegis_session` | signed session token (HttpOnly, SameSite=Strict, Secure in production, 60 min) |
| `aegis_csrf` | CSRF token, readable by the UI |

Every cookie-authenticated `POST/PUT/PATCH/DELETE` must send header `X-CSRF-Token` equal to the
`aegis_csrf` cookie. Programmatic clients may instead send `Authorization: Bearer <token>`.
`401` → not signed in · `403` → insufficient role or CSRF failure · `423` → account locked
(5 failures → 15 min) · `429` → rate limited.

Roles: **viewer** (read; may activate the kill switch) · **trader** (+ scans, backtests,
calendar entries, manual close, paper reset) · **admin** (+ risk config, policies, agent
config, brokers, users, strategy activation, resume trading).

## MT5 bridge authentication

`/api/mt5/bridge/*` endpoints are called only by the Windows bridge and authenticate with header
`X-Bridge-Token` (admin-created via `POST /api/mt5/token`, stored hashed, revoked by creating a new one).
They never accept user sessions. See [MT5.md](MT5.md).

## Endpoints

| Method | Path | Tag | Operation |
|---|---|---|---|
| GET | `/api/agents` | agents | Agents |
| PATCH | `/api/agents/{agent_id}` | agents | Update Agent |
| GET | `/api/agents/{agent_id}/decisions` | agents | Agent Decisions |
| POST | `/api/auth/login` | auth | Login |
| POST | `/api/auth/logout` | auth | Logout |
| GET | `/api/auth/me` | auth | Me |
| PUT | `/api/auth/me/preferences` | auth | Prefs |
| POST | `/api/auth/mfa/enable` | auth | Mfa Enable |
| POST | `/api/auth/mfa/setup` | auth | Mfa Setup |
| POST | `/api/auth/password` | auth | Change Password |
| GET | `/api/auth/users` | auth | List Users |
| POST | `/api/auth/users` | auth | Create User |
| GET | `/api/backtests` | backtesting | List Bt |
| POST | `/api/backtests` | backtesting | Run Bt |
| POST | `/api/backtests/upload` | backtesting | Run Bt Csv |
| GET | `/api/backtests/{bid}` | backtesting | Get Bt |
| GET | `/api/backtests/{bid}/export.csv` | backtesting | Bt Csv |
| GET | `/api/brokers` | settings | Brokers |
| POST | `/api/brokers` | settings | Add Broker |
| DELETE | `/api/brokers/{bid}` | settings | Del Broker |
| GET | `/api/calendar` | intelligence | Calendar |
| POST | `/api/calendar` | intelligence | Add Event |
| DELETE | `/api/calendar/{eid}` | intelligence | Delete Event |
| GET | `/api/execution/settings` | mt5 | Get Exec |
| PUT | `/api/execution/settings` | mt5 | Put Exec |
| GET | `/api/health` | system | Health |
| GET | `/api/intel/alerts` | intelligence | Suspicious |
| GET | `/api/intel/news` | intelligence | News |
| POST | `/api/intel/refresh` | intelligence | Intel Refresh |
| GET | `/api/intel/status` | intelligence | Intel Status |
| GET | `/api/intel/x` | intelligence | X Posts |
| GET | `/api/intel/x/watchlist` | intelligence | X Watchlist |
| POST | `/api/intel/x/watchlist` | intelligence | Add X Account |
| DELETE | `/api/intel/x/watchlist/{aid}` | intelligence | Del X Account |
| GET | `/api/killswitch` | safety | Ks Get |
| POST | `/api/killswitch/activate` | safety | Ks Activate |
| POST | `/api/killswitch/resume` | safety | Ks Resume |
| POST | `/api/learning/generate` | learning | Gen Recs |
| GET | `/api/learning/recommendations` | learning | Recs |
| POST | `/api/learning/recommendations/{rid}/approve` | learning | Rec Approve |
| POST | `/api/learning/recommendations/{rid}/gate` | learning | Rec Gate |
| GET | `/api/learning/report` | learning | Learning Report |
| GET | `/api/live/preflight` | safety | Live Preflight |
| GET | `/api/market/candles` | market | Candles |
| GET | `/api/market/orderbook` | market | Orderbook |
| GET | `/api/market/watchlist` | market | Watchlist |
| PUT | `/api/market/watchlist` | market | Set Watchlist |
| GET | `/api/mt5/bridge/commands` | mt5 | Bridge Commands |
| POST | `/api/mt5/bridge/commands/{cid}/result` | mt5 | Bridge Result |
| POST | `/api/mt5/bridge/history` | mt5 | Bridge History |
| POST | `/api/mt5/bridge/snapshot` | mt5 | Bridge Snapshot |
| GET | `/api/mt5/status` | mt5 | Mt5 Status |
| POST | `/api/mt5/token` | mt5 | Create Token |
| DELETE | `/api/mt5/token` | mt5 | Revoke Token |
| GET | `/api/notifications` | notifications | Notifications |
| GET | `/api/notifications/preferences` | notifications | Notif Prefs |
| PUT | `/api/notifications/preferences` | notifications | Put Notif Prefs |
| POST | `/api/notifications/test` | notifications | Notif Test |
| POST | `/api/notifications/{nid}/read` | notifications | Notification Read |
| GET | `/api/orders` | portfolio | Orders |
| POST | `/api/paper/reset` | portfolio | Paper Reset |
| GET | `/api/policies/{asset_class}` | agents | Get Policy |
| PUT | `/api/policies/{asset_class}` | agents | Put Policy |
| GET | `/api/portfolio` | portfolio | Portfolio |
| GET | `/api/positions` | portfolio | Positions |
| POST | `/api/positions/{pid}/close` | portfolio | Close Position |
| GET | `/api/proposals` | proposals | Proposals |
| POST | `/api/proposals/scan` | proposals | Scan Now |
| GET | `/api/proposals/{pid}` | proposals | Proposal Detail |
| GET | `/api/risk` | risk | Risk |
| PUT | `/api/risk/config` | risk | Put Risk |
| GET | `/api/settings` | settings | Settings View |
| POST | `/api/settings/token-unlocks` | settings | Add Unlock |
| GET | `/api/shadow` | shadow | Shadow Trades |
| GET | `/api/signals` | proposals | Signals |
| GET | `/api/signals/history` | mt5 | Signal History |
| GET | `/api/signals/pending` | mt5 | Pending Signals |
| POST | `/api/signals/{pid}/dismiss` | mt5 | Dismiss Signal |
| POST | `/api/signals/{pid}/execute` | mt5 | Execute Signal |
| GET | `/api/signals/track-record` | mt5 | Signals Track Record |
| GET | `/api/strategies` | backtesting | Strategies |
| POST | `/api/strategies/{key}/activate` | backtesting | Activate Strategy |
| POST | `/api/strategies/{key}/disable` | backtesting | Disable Strategy |
| POST | `/api/strategies/{key}/rollback` | backtesting | Rollback Strategy |
| POST | `/api/strategies/{key}/validate` | backtesting | Validate Strategy |
| GET | `/api/system/audit` | system | Audit Logs |
| GET | `/api/system/costs` | system | Costs |
| GET | `/api/system/events` | system | Recent Events |
| GET | `/api/system/logs` | system | Logs |
| GET | `/api/system/status` | system | System Status |
| GET | `/api/trades` | portfolio | Trades |
| GET | `/api/trades/export.csv` | portfolio | Trades Csv |

## Examples

```bash
B=https://trading.example.com
curl -c jar -H 'content-type: application/json' -d '{"email":"admin@example.com","password":"…"}' $B/api/auth/login
CSRF=$(awk '/aegis_csrf/{print $7}' jar)
curl -b jar $B/api/system/status
curl -b jar -X POST -H "x-csrf-token: $CSRF" -H 'content-type: application/json' -d '{"symbols":["BTCUSDT"]}' $B/api/proposals/scan
curl -b jar $B/api/proposals?limit=5
curl -b jar -X POST -H "x-csrf-token: $CSRF" -H 'content-type: application/json' \
     -d '{"reason":"manual halt","policy":"keep_protective"}' $B/api/killswitch/activate
```

`GET /api/proposals/{id}` returns the full **trade decision report**: asset, market, direction,
current/entry/stop/target, size, equity, max risk, fees, slippage, reward:risk, every agent
decision with evidence and reasons, excluded agents with reasons, market regime, verified news,
consensus result and expiry.
