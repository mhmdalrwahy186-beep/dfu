# Security

## Principles

1. **No trade execution.** No module imports, wraps or calls order or position functions
   (`order_send`, `order_check`, `positions_get`, OANDA order/trade endpoints, withdrawals).
   `test_no_trade_execution_code_anywhere` statically enforces this across `backend/app` and
   `mt5_bridge`. Broker access is read-only market data. Never give this system brokerage
   withdrawal permissions or trading-scoped API tokens. For OANDA, use a practice account token.
2. **Secrets only on the backend.** Everything sensitive comes from `.env` / environment
   variables (`SecretStr`). `.gitignore` excludes `.env*`, service-account JSON, databases and data.
   The frontend contains only Firebase *web* config, which consists of public identifiers.
   `/api/admin/config` reports which integrations are configured as booleans, never values.
3. **Least privilege.** Roles are `admin` and `viewer`. Viewers read. Admins change settings,
   run research jobs, cancel signals, operate the kill switch and approve production notifications.
   Telegram admin commands are restricted to `TELEGRAM_ADMIN_IDS`.

## Authentication

* **firebase mode:** the backend verifies Firebase ID tokens with `firebase-admin` (signature,
  expiry, revocation). Access requires a `role` custom claim (`scripts/set_role.py`) or a
  *verified* email listed in `ADMIN_EMAILS` / `VIEWER_EMAILS`. Open sign-ups get no access.
* **local mode:** random 40-byte URL-safe tokens (`scripts/create_local_token.py`). Only their
  SHA-256 is stored, and comparison is constant-time. The browser keeps the token in
  `sessionStorage`, which clears when the tab closes.
* **Login alerts:** the first authenticated request from a new IP for a subject is audited
  and sent to admin Telegram chats.
* **WebSocket:** the first message must carry a valid token, otherwise the socket closes with 4401.

## API hardening

* Per-IP token-bucket rate limiting (`RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_BURST`).
* Pydantic validation on every body and query (patterns, ranges, lengths); CSV uploads limited to 200 MB.
* Settings changes are validated as a whole model. Weights must sum to 100, thresholds must be
  ordered, and risk limits are bounded. Production approval and the kill switch have dedicated,
  audited endpoints; approval requires a typed confirmation.
* Generic 500 responses with no stack traces. Logs pass through a redaction filter (API keys,
  bot tokens, bearer tokens).
* Security headers (nosniff, DENY framing, no-referrer, no-store). OpenAPI docs are disabled when
  `ENVIRONMENT=production`. CORS allows only the configured origins.
* The PWA service worker never caches `/api` or `/ws`, so a stale price can't be shown as current.

## Untrusted external content (prompt-injection protection)

News titles and excerpts are **data**. The platform does not send them to any instruction-following
language model. Sentiment comes from deterministic rules plus optional FinBERT, a classifier that
does not follow instructions. In addition:
* HTML, scripts, control characters and zero-width/bidi characters are stripped, and text is truncated.
* Text that resembles injection ("ignore previous instructions", "system:", template markers,
  script tags…) is flagged `suspicious`. It is excluded from summaries, notifications and sentiment
  aggregation, and the dashboard hides its excerpt.
* URLs are restricted to http/https and tracking parameters are removed. An item counts as *official*
  only when its URL's domain belongs to that source.
* Telegram messages use HTML parse mode, and every dynamic value is escaped.

## Firebase

* `firebase/firestore.rules`: browsers can only read. Mirror collections need the viewer or admin
  claim, operational collections (logs, audit, paper trades, settings) need admin, and everything
  else is denied. Users may update only their own `language` / `theme`.
* The backend writes with the Admin SDK. Keep the service-account JSON outside the repository
  and readable only by your user.
* A quota guard caps daily writes and reads below the Spark free tier. Low-priority writes
  (snapshots, news) stop at 70 % of the budget so signal writes keep working.

## MT5 bridge

Token of at least 32 characters, compared in constant time; binds to `127.0.0.1` unless `BRIDGE_HOST`
is set. Read-only endpoints only. Never port-forward it to the internet. For remote dashboard
access, put the backend behind a TLS reverse proxy or a tunnel (e.g. Cloudflare Tunnel, Tailscale)
with authentication.

## Dependencies

* `pip-audit -r backend/requirements.txt` and `npm audit` (in `frontend/`) before each release.
* As of December 2026, `npm audit` reports advisories in `@grpc/grpc-js`, a transitive dependency of
  the Firestore Node SDK inside the `firebase` package. The dashboard imports only `firebase/app` and
  `firebase/auth`, and grpc-js is not part of the browser bundle. Re-check when Firebase publishes an
  update; do not apply `npm audit fix --force`, which downgrades Firebase to v9.

## Backup and recovery

`python -m scripts.backup [dir]` performs an online SQLite backup of both databases plus the model
registry. To restore, stop the backend and copy the files back into `DATA_DIR`. Settings, signals,
audit log and reports are all in `gold_ai_scalper.db`.

## Reporting

If you find a vulnerability, rotate the affected credentials first (Telegram token via @BotFather,
API keys at each provider, Firebase service-account key in the Google Cloud console), then fix
and redeploy.
