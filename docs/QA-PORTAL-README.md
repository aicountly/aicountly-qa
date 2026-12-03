# AICOUNTLY QA Portal

Internal QA Testing Agent for approved AICOUNTLY target applications.

## Scope

**In scope:** UI testing, dummy data, report/register verification, screenshots, traces, expected-vs-actual validation, QA report generation.

**Out of scope:** Source code changes, production DB writes, automatic fixes, developer agent behaviour.

## Architecture

```
React SPA  ───jwt──►  CI4.6 API  ───►  PostgreSQL
   ▲                     ▲                  ▲
   │                     │                  │
   └─ qa-reports/ ◄──── dedicated QA Worker (Playwright) ─┘
            (HTTPS X-Worker-Token)
```

Three independent processes (all owned by this repo / QA cPanel account):

- **web/** — React 19 SPA, served from cPanel `public_html/`.
- **server-php/** — CodeIgniter 4.6 REST API at `/api`, served from cPanel `public_html/api/`.
- **worker/** (`aicountly-qa-worker`) — dedicated Playwright worker on the QA cPanel host at `~/aicountly-qa-worker` (sibling of `public_html`). PM2 name **`aicountly-qa-worker`**. Not the shared `worker.apis.aicountly.com` process.

Sessions execute strictly one at a time. The worker uses `SELECT … FOR UPDATE SKIP LOCKED` so even multiple workers (not used in MVP) never race on the same row.

See [QA-WORKER.md](./QA-WORKER.md) for deploy path, PM2, and one-time AlmaLinux setup.

## Naming rules (strict)

- Tables: `qa_*` only
- Env vars: `QA_*` only
- Run IDs: `QA-RUN-YYYYMMDD-NNNN` (daily-rolling, generated atomically in the API)
- Folders for reports: `qa-reports/{product}/{YYYY-MM-DD}/{qa_run_id}/`
- Worker scripts use the same `qa:*` prefix

The repo never references any internal observation tool by name.

## Environment tiers

| Value                    | Production | Observer only | Data creation | File actions |
|--------------------------|------------|---------------|---------------|--------------|
| `sandbox`                | no         | no            | allowed       | allowed      |
| `gh_staging`             | no         | no            | allowed       | allowed      |
| `production_readonly`    | yes        | **yes**       | refused       | refused      |
| `production_restricted`  | yes        | **yes**       | refused       | refused      |
| `production_full_access` | yes        | no            | allowed       | allowed      |

Legacy values (`gh`, `prod_basic`, `prod_full`) are translated automatically and
rewritten in place by migration `2026-07-30-000025`. Full rules, including why
you must never write `str_starts_with($env, 'production')`:
[QA-ENVIRONMENTS.md](./QA-ENVIRONMENTS.md).

## Roles (assigned in Console)

| Role (Console slug)                    | Manage users / settings | Target profiles | Approve sessions | Run tests | View only |
|----------------------------------------|-------------------------|-----------------|------------------|-----------|-----------|
| Owner (`owner`)                        | ✓                       | ✓               | ✓                | ✓         | ✓         |
| QA Manager (`qa_manager`)              |                         | ✓               | ✓                | ✓         | ✓         |
| Developer Viewer (`developer_viewer`)  |                         |                 |                  |           | reports + error register |
| Auditor Viewer (`auditor_viewer`)      |                         |                 |                  |           | final reports + audit logs |

**Console is the source of truth for QA roles** (Console → Roles & Access,
https://console.aicountly.org, app code `qa`). QA keeps a local copy in
`qa_user_roles` (matched on `qa_roles.slug`) only so that `RoleFilter` can
enforce it; nothing in QA grants a role on its own any more.

- **Sign-in** (`/v1/auth/sso-callback`, `/v1/auth/controller-sso`,
  `/v1/auth/console-session`): when the Console payload carries `app_roles`, the
  user's local roles are **replaced** with exactly those slugs (a Console
  superadmin — `app_superadmin` / `global_superadmin` — gets every role,
  including Owner). An empty `app_roles` for a non-superadmin is refused with
  **403 "Access not assigned. Ask a Console superadmin to assign you a role."**
  and any existing local sessions of that user are revoked. `console_user_id`,
  `authz_version` and `roles_synced_at` are stored on `qa_users`.
  If the payload has **no `app_roles` key** (an older Console still deployed),
  existing local roles are kept and a user with none gets Developer Viewer;
  only a superadmin can ever be seeded with Owner.
- **Token refresh** (`POST /v1/auth/refresh`) and the **per-request re-check**
  (`JwtFilter`, once `roles_synced_at` is older than
  `QA_CONSOLE_RECHECK_MINUTES`, default 15) call
  `GET {CONSOLE_API_URL}/portal/controller-apps/user-access?app_code=qa&console_user_id=…`
  (or `&email=…`) with `Authorization: Bearer {CONSOLE_API_TOKEN}`:
  - `exists:false`, `active:false` or `app_access:false` (or no roles) → refused
    (403), local roles dropped and `sessions_revoked_at` set, so every token
    issued before it is rejected (401) on its next request;
  - otherwise local roles are replaced with `app_roles` and the request /
    refreshed token uses them;
  - Console unreachable (network error, non-2xx, unusable body): allowed only if
    `roles_synced_at` is within the last **12 hours**, otherwise refused (401,
    "Console could not be reached … sign in again"). Failures are cached for 60 s
    so a Console outage does not add a timeout to every request.
  - `CONSOLE_API_URL` or `CONSOLE_API_TOKEN` not set: a warning is logged on
    refresh and roles are only taken from Console at sign-in (dev/test
    behaviour). **Production must set both.**
- `JwtFilter` attaches the user's *current* local roles to each request (not the
  roles frozen in the token) and refuses inactive users immediately.
- Optional cron sweep for idle users: `php spark qa:console-roles-sync`
  (e.g. every 15 minutes).

**Token lifetime and revocation lag.** QA issues a single bearer token
(`QA_JWT_TTL_MINUTES`, default 720 = 12 h); there is no separate refresh token.
With `CONSOLE_API_TOKEN` configured, a role change or revocation in Console takes
effect on the user's next request after at most `QA_CONSOLE_RECHECK_MINUTES`
(15 min), or sooner on refresh / the cron sweep. Without it, Console changes
apply only at the next sign-in, i.e. up to the full token TTL.

The Users API (`/v1/users`) still lists users and can deactivate them locally
(`status`), but rejects any `roles` field with 403 "Roles are assigned in
Console → Roles & Access (https://console.aicountly.org)."

Roles are enforced by `app/Filters/JwtFilter.php` + `app/Filters/RoleFilter.php`;
the sync logic lives in `app/Services/ConsoleAccess/`.

## Secrets

Stored in env files only (never committed):

- `QA_JWT_SECRET` — HS256 signing key (≥32 chars). Generate: `php -r "echo bin2hex(random_bytes(32));"`
- `CONSOLE_API_URL` — Console API base (`https://console.aicountly.org/api`), used for SSO and the role pull.
- `CONSOLE_API_TOKEN` — Console per-product key with capability `staff.roles`, bound to app `qa`. Required in production for refresh / periodic role re-checks (see Roles above).
- `QA_VAULT_KEY`  — AES-256-GCM credential key (64 hex chars). Generate: `php -r "echo bin2hex(random_bytes(32));"`
- `QA_WORKER_TOKEN` — long-lived shared secret used by the worker. Generate: `php -r "echo bin2hex(random_bytes(48));"`
- Target app passwords are AES-256-GCM encrypted via `App\Libraries\Vault` before being persisted. The worker fetches them only at session start through `/api/v1/worker/credentials/{id}`.
- GitHub Actions secrets: `PROD_SSH_HOST`, `PROD_SSH_PORT`, `PROD_SSH_USER`, `PROD_REMOTE_ROOT`, `PROD_SSH_PRIVATE_KEY`, `VITE_API_URL`, `VITE_APP_NAME`, plus `QA_*` API secrets.

## Setup walkthrough

### 1. PostgreSQL

```bash
createdb qa_aicountly
```

### 2. API

```bash
cd server-php
cp .env.example .env
# Edit .env:
#   QA_DB_HOST, QA_DB_PORT, QA_DB_NAME, QA_DB_USER, QA_DB_PASSWORD
#   QA_JWT_SECRET, QA_VAULT_KEY, QA_WORKER_TOKEN
#   QA_ALLOWED_ORIGINS=http://localhost:5173,https://qa.aicountly.org
composer install
php spark migrate
php spark db:seed RolesSeeder
php spark db:seed OwnerSeeder              # prints initial password — change on first login
php spark db:seed BooksTestDataPackSeeder
php spark db:seed BooksExpectedResultsSeeder
php spark db:seed ValidationRulesSeeder
php spark db:seed SettingsSeeder
php -S 0.0.0.0:8080 -t . index.php
# Health:  http://localhost:8080/health
```

### 3. Web

```bash
cd web
cp .env.example .env
# VITE_API_URL=http://localhost:8080
# VITE_APP_NAME=AICOUNTLY QA Portal
npm install
npm run dev
# Open http://localhost:5173 — sign in with the seeded owner.
```

### 4. Dedicated QA worker (in this repo)

```bash
cd worker
cp .env.example .env
# QA_API_URL=http://localhost:8080/api   # or https://qa.aicountly.org/api
# QA_WORKER_TOKEN=<same value as server-php/.env>
# QA_WORKER_ID=aicountly-qa-worker
# QA_REPORTS_DIR=../qa-reports
npm install
npx playwright install chromium
npm run build
npm start
```

Production path on the **QA** cPanel account: `~/aicountly-qa-worker` with PM2 name **`aicountly-qa-worker`**. Deployed by the same cPanel GitHub Actions workflow as web + API. Full one-time WHM commands: [QA-WORKER.md](./QA-WORKER.md).

The worker polls every `QA_POLL_INTERVAL_MS` ms, claims the next `queued` session, executes it end-to-end, then loops.

## Worker scripts

| Script              | Purpose                                                                                                                 |
|---------------------|--------------------------------------------------------------------------------------------------------------------------|
| `npm start`         | Default poll-and-claim loop                                                                                              |
| `npm run qa:basic-check` | One-shot prod-safe run: login + nav + report-page loads only                                                       |
| `npm run qa:run-session` | One-shot: claim the next queued session, run it, then exit                                                          |
| `npm run qa:books`  | Loop, but only claim books-product sessions                                                                              |
| `npm run qa:reports -- --run-dir=qa-reports/books/2026-06-19/QA-RUN-20260619-0001` | Rebuild consolidated HTML/JSON from existing session reports |
| `npm run qa:validate`    | Re-run validation engines over existing session JSON (stub in v1)                                                   |
| `npm run qa:cleanup`     | Cleanup data tagged with a qa_run_id via the target UI; refuses to run on any production tier                      |

## QA run lifecycle

```
1. Owner / QA Manager creates Target App Profile + credentials.
2. New QA Run page →  pick profile, write master prompt.
3. SessionPlannerService generates a draft session plan from product templates.
4. Reviewer (Owner / QA Manager) edits / reorders / removes sessions, then Approves.
5. Each approved session is enqueued in qa_sessions with status=queued.
6. Worker polls /worker/next-session → claims oldest queued session.
7. Worker logs in through identity → the claimed profile’s product-scoped Jump To → password, verifies the resulting host against profile `base_url` / `allowed_domains`, runs steps, captures evidence, and posts the result. OTP/2FA or ambiguous/unsafe paths can pause as `awaiting_decision`.
8. API writes session report (HTML + JSON) under qa-reports/{product}/{date}/{qa_run_id}/.
9. When no queued sessions remain, API builds the consolidated final report.
10. Reports are surfaced in /qa-reports and /qa-runs/:id in the UI.
```

## New QA Run intake

The form is Title + Target App Profile + Environment (synced from the profile,
overridable to a *stricter* tier) + Master Prompt with a sample selector. There
is no "generation mode" — `prompt_kind` defaults to `template`.

```
GET  /api/v1/master-prompts-samples?product_name=books
     -> {ok,data:{recommended:[{id,label,description,product,prompt}],other:[…]}}

POST /api/v1/master-prompts
     body {target_profile_id, environment, title, prompt_text}
     -> {ok,data:{qa_run_id, prompt_id, plan_id, session_plan}}
```

Samples are files, not code: `samples/prompts/manifest.json` plus one `.txt` per
sample. Every QA sample is error-detection or data-correctness focused. Feature
gap, UX, and competitor prompts belong on the smoke portal.

The submitted environment must not be *less* restrictive than the profile's own
tier — a sandbox profile may be run as `production_readonly`, but an
observer-only profile can never be run as sandbox.

## Deleting and cancelling

| Action | Route | Role | Behaviour |
| --- | --- | --- | --- |
| Cancel a run | `POST /api/v1/runs/{qaRunId}/cancel` | Owner, QA Manager | Cancels queued/active sessions and pending decisions, writes Error Register entries so nothing disappears silently |
| Delete a run | `DELETE /api/v1/runs/{qaRunId}` | Owner | Removes the on-disk run folder, then cascades sessions, results, validations, decisions, and file I/O tests |
| Delete a session | `DELETE /api/v1/sessions/{id}` | Owner | Removes its results, validations, events, decisions, file I/O tests, report rows, and its evidence folder. Refused while claimed / running / awaiting_decision |
| Delete an error | `DELETE /api/v1/error-register/{id}` | Owner | Hard delete |
| Clear errors | `DELETE /api/v1/error-register/clear` | Owner | Scoped by `qa_run_id`, `product_name`, `module`, or `status`; at least one scope is required |
| Delete a profile | `DELETE /api/v1/target-profiles/{id}` | Owner | **Cascade**: cleans each related run's files first, then deletes runs, credentials, and the profile. Refused while any of its sessions is still executing |

## Reports — folder layout

```
qa-reports/
  books/
    2026-06-19/
      QA-RUN-20260619-0001/
        session-001-login-and-company-context/
          screenshots/   001-after-login.png …
          file-io/       bank-statement-round-trip/{fixture,downloaded}
          trace.zip
          report.html
          report.json
          report.cursor-prompts.md
        session-002-ledger-masters/
          …
        consolidated.html
        consolidated.json
        consolidated.cursor-prompts.md
```

Both worker and API write under the same root (`QA_REPORTS_DIR`). The folder is gitignored.

### What a report contains

Session reports carry run/session meta, environment tier, status + severity,
failed steps, every validation with expected vs actual, `decisions_taken`,
`file_io_tests` (including row counts, changed cells, and numeric totals),
screenshots embedded as data URIs so the HTML stays portable when downloaded,
a plain-English `human_summary`, and a developer prompt pack.

The consolidated report adds totals, top errors grouped by rule, the file I/O
pass rate and data-verification roll-up, all decisions taken, and links to each
session report.

### Developer prompt packs

Every session writes `report.cursor-prompts.md`, and every run writes
`consolidated.cursor-prompts.md`. These are **error-fix** prompts — reproduce
steps, expected vs actual, evidence, done-when — never feature or UX
suggestions (that is the smoke portal's job).

```
GET /api/v1/reports/session/{sessionId}/prompts
GET /api/v1/reports/{qaRunId}/prompts
```

Both default to JSON `{ok:true,data:{…,markdown}}`. Add `?format=md` (or send
`Accept: text/markdown`) for the raw markdown body.

## Adding a new product / session template

1. Create `server-php/app/Database/Templates/<product>/_index.json` listing the templates (`code`, `name`, `module`, `order`, `splits`).
2. Add one JSON per template `code` next to `_index.json`. Each JSON must include `steps[]` and `validations[]`. See `BKS_003_LEDGER.json` for a fully-wired example.
3. (Optional) Add a test data pack and expected results seeder under `server-php/app/Database/Seeds/`.
4. (Optional) Add product-specific validation rules via `ValidationRulesSeeder`.

The in-repo worker (`worker/`) consumes templates declaratively. Upgrade `worker/runner/stepRunner.ts` (and related modules) when adding new step kinds. Supported additions include `expect_login_outcome`, `expect_product_host` (`AUTH_PRODUCT_HOST_MATCH`), `ask_decision`, and Books File I/O kinds (`file_import`, `expect_import_result`, `file_export`, `compare_file_roundtrip`, `file_upload_expect_rejected`, `assert_file_upload_blocked`).

Claimed jobs include an additive `runtime_contract`: ordered Jump To candidates derived from `product_name`, plus the expected base URL, allowed domains, one-recovery policy, and `AUTH_PRODUCT_HOST_MATCH` validation code. Candidate order must win over dropdown order. A mismatch that remains after one direct navigation is a critical QA error; the worker attaches the landed URL, selected Jump To, expected/actual hosts, and screenshot instead of scanning the wrong product.

## Mid-run operator decisions

The worker first asks decision memory for the product/environment/situation. Valid remembered options are audited without pausing. Otherwise it creates a pending decision, the API sets the session to `awaiting_decision`, and the portal polls the run’s pending decisions. Owner or QA Manager answers with an option id, optional note, and optional remember flag; the API resumes the session to `running`/`claimed`.

While paused, the worker must heartbeat its lease, poll the decision, and time it out after 30 minutes. It then executes the selected action and resumes or finishes. `abort_session` and `mark_blocked` always produce an Error Register entry. Reports include situation, selected choice, and whether a human or memory supplied it.

The QA decision routes are:

- Worker token: `POST /v1/worker/decisions`, `GET /v1/worker/decisions/{id}`, `POST /v1/worker/decisions/{id}/timeout`, `GET /v1/worker/decision-memory`.
- Owner/QA Manager JWT: `GET /v1/runs/{qaRunId}/decisions`, `POST /v1/runs/{qaRunId}/decisions/{id}/answer`, `GET /v1/runs/{qaRunId}/decisions/{id}/screenshot`.

## Portal isolation checklist

QA and smoke must remain isolated by API URL/token, process name (`aicountly-qa-worker` vs smoke’s PM2 name), poll loop, report root, and product-specific Jump To. Checklist after deploy: QA Jump To login, deliberate wrong-product host failure with evidence, Live Log heartbeat/progress, evidence upload, decision pause/answer/resume, Books sandbox File I/O, production upload refusal. Restart each portal’s worker independently and confirm neither claims the other portal’s jobs.

## Books — fully wired end-to-end session (proof point)

The **Ledger Masters** (`BKS_003_LEDGER`) session is wired all the way through:

- Selector map with `selector_options[]` fallbacks
- 3 deterministic ledgers (`{QA_RUN_ID} Customer A`, `Supplier A`, `HDFC Bank`)
- After creation, the ledger list is re-read and asserted for visibility
- Validation rules: `UI_REQUIRED_FIELDS`, `UI_SAVE_WORKS`, `UI_NO_BLANK_PAGE`, `UI_NO_CRITICAL_CONSOLE`, `UI_NO_UNHANDLED_API`, `CTX_PERSISTENCE`
- Screenshot + trace + console + network capture written under the session directory
- Session report HTML/JSON, then consolidated report

Other Books templates ship as JSON only; running them requires no additional code changes.

## What ships disabled or stubbed (intentional)

| Feature                                  | Status           | How to enable                                                  |
|------------------------------------------|------------------|----------------------------------------------------------------|
| LLM session planner                      | Off              | Settings → `llm_enabled=true`, set `QA_LLM_PROVIDER/API_KEY` |
| flow.aicountly.org ticket webhook        | Off              | Settings → `flow_webhook_enabled=true`, set webhook URL       |
| Production write unlock                  | Off              | Settings → `production_unlock.enabled=true` (Owner only)      |
| Cleanup on production targets            | Always refused   | Run cleanup only against sandbox / gh                          |

## Security guardrails

- **API layer**: `ProductionGuardFilter` blocks data_creation writes on any production tier unless Owner unlock is active, and blocks observer-only tiers (`production_readonly`, `production_restricted`) even when the unlock is on. `RoleFilter` enforces Owner / QA Manager / Viewer access. `JwtFilter` validates every authenticated route.
- **Worker layer**: `safeActionGuard` refuses to click any button whose text matches `Delete | Remove | Reset | Finalize | File Return | Generate E-Invoice | Generate E-Way Bill | Submit to GST | Sync Live | Approve | Reject | Post Permanently` on production targets. Throws `SafeActionBlocked`; the session is marked `blocked_by_safe_guard`.
- **Frontend layer**: `ProductionBanner` is shown across the SPA when the active target is production. Forms disable destructive actions client-side.
- **Audit log**: every login, profile change, credential rotation, plan generation, session approval, session execution, credential fetch, screenshot capture, settings change is appended to `qa_audit_logs`. Append-only — never updated.

## CI / CD

- `.github/workflows/deploy-prod-cpanel.yml` (manual) deploys:
  - `web/dist` → `public_html/`
  - `server-php/` → `public_html/api/`
  - `worker/` → `~/aicountly-qa-worker` (an administrator then restarts the worker's system service)

Worker `.env` is never written by GitHub Actions (create once on the server). Details: [QA-WORKER.md](./QA-WORKER.md).
