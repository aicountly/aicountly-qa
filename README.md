# aicountly-qa

Internal **QA Testing Agent** portal for AICOUNTLY — [qa.aicountly.org](https://qa.aicountly.org).

## Purpose

- Functional and UI workflow testing of approved AICOUNTLY target apps
- Deterministic dummy data entry tagged with a unique `qa_run_id`
- Sequential Playwright session runs with screenshot, trace, console and network capture
- Accounting / report / UI validation against expected results
- Session-wise and consolidated QA reports (HTML + JSON)

This portal **does not**:
- modify target app source code or templates
- write directly to target app databases
- apply automated fixes
- behave like a developer agent

It is testing & reporting only. Code fixes belong in the target product repo.

## AI Brain (optional vision-agent mode)

QA uses the same three-provider AI brain as the sibling smoke portal: Gemini 2.5
Flash for screenshot review (gpt-4o-mini fallback), and an OpenAI + Perplexity
council arbitrated by Gemini for text tasks (synthetic data, data-quality
analysis, competitor feature-gap review). Provider keys live only in
`server-php/.env`; the worker never holds them and proxies every call through
`POST /v1/worker/brain/invoke`.

By default, sessions still run today's deterministic, template-driven step
execution — nothing changes unless `brain.agent_mode` is explicitly switched
from `template` to `agent`, in which case the worker drives the browser with
a vision agent instead, bounded by a mandatory data-capture contract so it
can never falsely report a passing session without having read the numbers
under test. This still only tests and reports — it never fixes target app
code. See [docs/QA-BRAIN.md](docs/QA-BRAIN.md) for the full architecture.

## Stack

| Layer    | Technology                                                        |
|----------|-------------------------------------------------------------------|
| Frontend | React 19 + Vite + Tailwind (existing green AICOUNTLY palette)    |
| Backend  | PHP CodeIgniter 4.6 + PostgreSQL (QA JWT; roles from Console)   |
| Worker   | Node 20+ + Playwright in-repo (`worker/`, PM2 `aicountly-qa-worker`) |

## Access & roles

Sign-in is Console SSO only, and **Console assigns QA roles** (Console → Roles &
Access, app code `qa`: `owner`, `qa_manager`, `developer_viewer`,
`auditor_viewer`). QA replaces its local roles with Console's at every sign-in,
on token refresh and every `QA_CONSOLE_RECHECK_MINUTES` (default 15) of use. A
user with no QA role in Console is refused ("Access not assigned. Ask a Console
superadmin to assign you a role."). Production must set `CONSOLE_API_URL` and
`CONSOLE_API_TOKEN` (per-product key, capability `staff.roles`) in
`server-php/.env`. Details, token lifetime and revocation lag:
[docs/QA-PORTAL-README.md#roles-assigned-in-console](docs/QA-PORTAL-README.md#roles-assigned-in-console).

Tests: `cd server-php && composer test:unit` (no DB); the SSO/refresh feature
suite needs a scratch PostgreSQL database — see `server-php/phpunit.xml.dist`.

## Repo layout

```
web/                      React QA portal (SPA)
server-php/               CodeIgniter 4.6 API
  app/Config/            Routes, Filters, Database, Services
  app/Controllers/Api/V1 REST controllers (Auth, Runs, Sessions, Worker…)
  app/Filters/           JwtFilter, RoleFilter, ProductionGuardFilter, WorkerAuthFilter
  app/Libraries/         Vault (AES-256-GCM), Jwt, RunIdGenerator
  app/Models/            One per qa_* table
  app/Services/          SessionPlannerService, ReportService, AuditService
  app/Database/
    Migrations/          18 + run-sequence migrations
    Seeds/               Roles, Owner, Books pack, Expected results, Rules, Settings
    Templates/books/     25+ session templates as JSON
worker/                   Dedicated Playwright worker (aicountly-qa-worker)
docs/                     Setup + architecture (+ QA-WORKER.md)
qa-reports/               Generated reports (gitignored)
.github/                  Deploy workflow (cPanel: web + api + worker)
```

## Quick start (local dev)

### 1. Database

```bash
createdb qa_aicountly
```

### 2. Backend API (CodeIgniter 4.6)

```bash
cd server-php
cp .env.example .env
# Set QA_DB_*, QA_JWT_SECRET (>=32 chars), QA_VAULT_KEY (64 hex chars), QA_WORKER_TOKEN,
# CONSOLE_API_URL + CONSOLE_API_TOKEN (Console role pull; required in production)
composer install
php spark migrate
php spark db:seed RolesSeeder
php spark db:seed OwnerSeeder            # prints initial owner password
php spark db:seed BooksTestDataPackSeeder
php spark db:seed BooksExpectedResultsSeeder
php spark qa:repair-json [--apply]   # once after the 2026-10-14 deploy: rewrites JSON values an older release stored double-encoded
php spark db:seed ValidationRulesSeeder
php spark db:seed SettingsSeeder
php -S 0.0.0.0:8080 -t . index.php       # local API server
```

### 3. Frontend (React)

```bash
cd web
cp .env.example .env                     # set VITE_API_URL=http://localhost:8080
npm install
npm run dev
```

### 4. Playwright worker (dedicated, in this repo)

```bash
cd worker
cp .env.example .env                     # QA_API_URL + QA_WORKER_TOKEN (QA_* only)
npm install
npm run playwright:install
npm run build
npm start                                # banner: AICOUNTLY QA Worker (dedicated)
```

Production (QA cPanel): `~/aicountly-qa-worker`, PM2 name **`aicountly-qa-worker`**. See [docs/QA-WORKER.md](docs/QA-WORKER.md).

## Production deployment

- `.github/workflows/deploy-prod-cpanel.yml` (manual) ships:
  - `web/dist` → `public_html/`
  - `server-php/` → `public_html/api/`
  - `worker/` → `~/aicountly-qa-worker` (an administrator then restarts the worker's system service)
- Worker auth is unchanged: `X-Worker-Token` / `QA_WORKER_TOKEN` against the QA API.

See [docs/QA-PORTAL-README.md](docs/QA-PORTAL-README.md) and [docs/QA-WORKER.md](docs/QA-WORKER.md) for setup, runtime contracts, and WHM one-time commands, and [docs/QA-BRAIN.md](docs/QA-BRAIN.md) for the AI Brain architecture.
