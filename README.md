# MOJU ROCKET

AI-powered China manufacturing procurement intelligence.

MOJU ROCKET answers: what should this cost, who can make it, what factories actually quoted, what the risks are, and what to do next.

**Reference cost is not a factory quote. A factory quote is not a MOJU Rocket recommendation.**

V1 covers **injection mold** procurement only.

## Stack

- Frontend: Next.js (App Router), TypeScript, Tailwind, shadcn/ui
- Backend: Python 3.11 FastAPI
- Database / Auth / Storage: Supabase
- AI: OpenRouter only
- Payments: Stripe Checkout
- PDF: ReportLab

## Local development

1. Copy `.env.example` to `.env` and `frontend/.env.local.example` to `frontend/.env.local`. Fill in the Supabase keys.
2. From the repo root, start both services (reuses ports 3000/8000 if they are already this app):

```bash
npm run dev
```

Then open http://localhost:3000. Backend health: http://127.0.0.1:8000/health.

Hosted Supabase is already configured in the env templates. Local Docker is optional:

```bash
npx supabase start
npx supabase migration up
```

To start services separately:

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend
npm install
npm run dev
```

Promote an operator (after signup) in SQL, then refresh the JWT:

```sql
update public.users set role = 'muju_admin' where email = 'you@example.com';
```

Also set `raw_app_meta_data.role` and `company_id` via the Supabase Auth admin API (never `user_metadata`).

Without live API keys the app uses adapters **in local development only**:

- OpenRouter missing locally → structured mock extraction (still validated, flagged `used_mock`)
- Production + missing OpenRouter key → analysis fails closed (`AI_PROVIDER_NOT_CONFIGURED`); mock is never used
- Stripe missing → development checkout that records a paid `payments` row
- Email missing → console logger

Set `OPENROUTER_API_KEY` in `/opt/moju-rocket/.env` on the Hostinger VPS (docker-compose `env_file`). GitHub Actions can also inject the same secret named `OPENROUTER_API_KEY` during VPS deploy; the value is written into the VPS `.env` and is never logged.

## Tests

```bash
cd backend
pytest
```

Apply the V1 hardening migration after pulling this change:

```bash
npx supabase db push
```

or, for local Supabase:

```bash
npx supabase migration up
```

## Hostinger

The Next.js frontend is live at **https://mujurocket.com** on Hostinger Node.js hosting.

This repo is a monorepo. Hostinger Node.js web apps run the frontend; the FastAPI API needs a VPS (or any host that can run Docker/Python). Creating an RFQ after login still needs that API (`API_PROXY_URL`).

The public Supabase URL and publishable key are included in the production frontend (they are browser-public; RLS still protects data). Redeploy the Node.js app to pick them up. Never commit the **service-role** or **secret** key.

After a deploy, `https://mujurocket.com/api/public-config` reports `configured: true` when login can start.

This repo is a monorepo. Hostinger Node.js web apps can run the Next.js frontend; the FastAPI API needs a VPS (or any host that can run Docker/Python). The recommended production setup is a Hostinger VPS with Docker Compose, which serves the UI and API on one domain.

### Option A — Hostinger VPS (full app)

1. Create an Ubuntu VPS and attach your domain’s A record to the VPS IP.
2. Install Docker and clone this repository to `/opt/moju-rocket`.
3. Copy `.env.example` to `.env`. Set production values:

   - `APP_ENV=production`
   - `APP_URL=https://your-domain`
   - `CORS_ORIGINS=https://www.your-domain` (if you use www)
   - Leave `NEXT_PUBLIC_API_URL` empty so the browser calls `/api` on the same origin
   - Fill Supabase, OpenRouter, and Stripe keys

4. Deploy:

```bash
bash scripts/deploy-hostinger.sh
```

Nginx in `deploy/hostinger/nginx.conf` proxies `/` to Next.js and `/api` plus `/health` to FastAPI. After it is up: `curl -fsS http://127.0.0.1/health`. TLS must cover both `mujurocket.com` and `www.mujurocket.com`; see `docs/tls.md`.

Automatic production deploys run from GitHub Actions:

```text
push main
    ↓
CI release tests (migration-check, migration-chain, backend-tests,
postgres-integration, frontend-tests, e2e-playwright)
    ↓
ONLY IF ALL REQUIRED TESTS PASS
    ↓
automatic Hostinger deployment to /opt/moju-rocket
    ↓
exact GitHub commit SHA deployed (github.sha)
```

Configure these GitHub Actions secret **names** (never commit values): `HOSTINGER_SSH_HOST`, `HOSTINGER_SSH_USER`, `HOSTINGER_SSH_KEY`, `DATABASE_URL`, `OPENROUTER_API_KEY`. Automatic deployment does **not** require `HOSTINGER_VPS_DEPLOY`.

A deployment failure fails the GitHub workflow. Manual/emergency deploys remain available via **Actions → Hostinger VPS deploy** (`workflow_dispatch`): supply a commit SHA or ref; it is resolved to an exact SHA before the VPS is updated.

### Option B — Hostinger Node.js web app (frontend only)

Requires Business or Cloud hosting with Node.js web apps.

1. In hPanel: **Websites** → **Add Website** → **Node.js web app** → **Import Git repository**.
2. Connect GitHub and select `hecartol-prog/muju-rocket-app`.
3. Use these build settings:

   | Setting | Value |
   | --- | --- |
   | Framework | Next.js |
   | Root directory | `frontend` |
   | Branch | `main` |
   | Node.js | 22 |
   | Build script | `build` |
   | Output directory | `.next` |

4. Set environment variables (injected at build and runtime):

   - `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `API_PROXY_URL` = public FastAPI origin (for example `https://api.your-domain`) so `/api` and `/health` rewrite to the backend
   - Leave `NEXT_PUBLIC_API_URL` empty when using `API_PROXY_URL`
   - Optional: `NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY`

   Hostinger’s Supabase wizard sets `SUPABASE_URL` and `SUPABASE_ANON_KEY`; the frontend accepts those names as aliases, but prefer the `NEXT_PUBLIC_*` keys.

5. Deploy the FastAPI API on a VPS (Option A without the `web`/`proxy` services, or any Python host). Point `APP_URL` at the Node.js site URL and set `CORS_ORIGINS` if the browser calls the API directly.

To deploy the frontend with a Hostinger API token (without putting the key in git):

1. Create the Node.js website in hPanel if it does not exist yet.
2. In GitHub: **Settings → Secrets and variables → Actions**. Add `HOSTINGER_API_TOKEN` and `HOSTINGER_DOMAIN`. Optionally add `HOSTINGER_USERNAME`.
3. Add repository variable `HOSTINGER_NODE_DEPLOY=true`.
4. Push to `main`, or run **Hostinger Node.js deploy** from Actions.

Locally:

```bash
export HOSTINGER_API_TOKEN=...   # from hPanel → API
export HOSTINGER_DOMAIN=your-domain
python3 scripts/hostinger_nodejs_deploy.py --list
python3 scripts/hostinger_nodejs_deploy.py
```

Stripe webhook URL: `https://your-domain/api/v1/webhooks/stripe`.

### Cursor MCP (Hostinger VPS)

This repo’s [`.cursor/mcp.json`](.cursor/mcp.json) wires the official Hostinger MCP servers for **Cursor Desktop** (`npx`, not Windows-only `npx.cmd`). It does **not** enable Hostinger tools on Cloud Agents. Never commit `HOSTINGER_API_TOKEN`.

**Cloud Agents:** add a personal HTTP MCP at [cursor.com/agents](https://cursor.com/agents) (MCP dropdown), or a team server under **Dashboard → Integrations & MCP**:

- Transport: HTTP (not stdio, not SSE)
- URL: `https://mcp.hostinger.com`
- Auth: Hostinger OAuth in the browser

Start a **new** Cloud Agent after it shows as connected. That one remote server already includes VPS, domains, DNS, billing, hosting, and Reach.

**Cursor Desktop:** install [Hostinger Connector](https://github.com/hostinger/hostinger-cursor-plugin) from the marketplace (`/add-plugin https://github.com/hostinger/hostinger-cursor-plugin`), or use this project’s `.cursor/mcp.json`. Requires Node.js 20+ on `PATH`. Confirm **Tools & MCP** shows `hostinger-vps` connected. First tool call opens Hostinger login (or set `HOSTINGER_API_TOKEN` in the OS environment). If you only need VPS, disable the other five servers to stay under Cursor’s tool-count limit. Do not also keep the Hostinger VS Code extension — it duplicates every server.
