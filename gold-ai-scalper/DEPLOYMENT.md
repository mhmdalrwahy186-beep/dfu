# Deployment

The target running cost is **zero**: the engine runs on your own computer, the dashboard can be
served by Firebase Hosting (Spark plan) or locally, and alerts go through the free Telegram Bot API.

## 1. Local always-on engine

* **Windows (native MT5):** create a scheduled task or NSSM service that runs
  `backend\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000` in `backend\`, at logon, restarting on failure.
  Keep MT5 open and logged in. In *Power options*, disable sleep.
* **macOS:** a `launchd` agent (`~/Library/LaunchAgents/com.gold.scalper.plist`) with `KeepAlive=true`
  that runs the venv's `uvicorn`. Prevent sleep with `caffeinate -s` or Energy settings.
* **Linux:** a systemd unit:
  ```ini
  [Service]
  WorkingDirectory=/opt/gold-ai-scalper/backend
  EnvironmentFile=/opt/gold-ai-scalper/.env
  ExecStart=/opt/gold-ai-scalper/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
  Restart=always
  User=gold
  ```
* **Docker (macOS/Linux):** `docker compose up -d --build`. Use `PROVIDER_ORDER=mt5_bridge` or `oanda`.
* **Linux server with your broker's MT5 (no PC needed):** `sudo bash gold-ai-scalper/deploy/linux/install.sh` installs MT5 under Wine on a virtual display, the read-only bridge as a systemd service, the app in Docker (localhost only) and Tailscale for private phone access. Step-by-step Arabic guide: [deploy/linux/README_AR.md](deploy/linux/README_AR.md). Running the MetaTrader5 Python package under Wine is community-proven but not officially supported by MetaQuotes.

Without power, internet or a running process, nothing is analysed and nothing is sent. The
System Health page and Telegram alerts report data outages.

## 2. Dashboard

* **Local:** `npm run build` in `frontend/`, then serve `dist/` behind the same origin as the API
  (the Docker `web` service does this with nginx), or use `npm run dev` for development.
* **Firebase Hosting:**
  ```bash
  npm i -g firebase-tools
  cd frontend && cp .env.example .env.local   # VITE_API_BASE_URL=https://<your tunnel host>, VITE_FIREBASE_*
  npm run build
  cd ../firebase && cp .firebaserc.example .firebaserc   # set project id
  firebase login
  firebase deploy --only hosting,firestore:rules,firestore:indexes
  ```
  Add the hosting origin to `CORS_ORIGINS` and set `PUBLIC_BASE_URL` to it (used in Telegram links).

## 3. Reaching the local API from your phone

The browser must reach the backend over HTTPS. Free options: **Cloudflare Tunnel**
(`cloudflared tunnel --url http://127.0.0.1:8000`, or a named tunnel on your domain) or
**Tailscale** (private network; works with the dashboard served locally). Never open the port
directly on your router. Keep `AUTH_MODE=firebase` or strong local tokens.

## 4. Firebase Authentication

1. Create a Firebase project (Spark plan), and enable *Email/Password* and optionally *Google* sign-in.
2. Create a web app and copy its config into `frontend/.env.local` (`VITE_FIREBASE_*`).
3. Create a service-account key (Project settings → Service accounts). Store the JSON **outside** the repo
   and set `FIREBASE_CREDENTIALS_PATH` and `FIREBASE_PROJECT_ID`.
4. `AUTH_MODE=firebase`, then grant roles: `python -m scripts.set_role you@example.com admin`.
5. Optional mirror: `FIRESTORE_SYNC_ENABLED=true` (budgets keep usage inside the free tier).

## 5. Telegram

1. Create a bot with @BotFather and set `TELEGRAM_BOT_TOKEN`.
2. Send `/start` to the bot, get your numeric id (e.g. from @userinfobot) and set `TELEGRAM_ADMIN_IDS`.
3. `TELEGRAM_ENABLED=true`. Signals go to admins only, tagged PAPER.
4. Production broadcast after validation: create a channel, add the bot as admin, set `TELEGRAM_CHANNEL_ID`
   (e.g. `@yourchannel` or `-100…`) and `APP_MODE=live_signals`, then approve on the Admin page.

## 6. Upgrades & backups

Back up first (`python -m scripts.backup`), then pull, reinstall requirements, run `pytest`,
rebuild the frontend and restart. Schema changes are additive (`CREATE TABLE IF NOT EXISTS`).
