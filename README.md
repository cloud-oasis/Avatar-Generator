# Avatar Generator

**Core AI md5a Gateway** — a chain-verified avatar registry service.

Every avatar minted through this gateway receives an md5a chain
identity (`artkey` → `artistkey` → `mint_id` → `master_seal`) linked
to the record before it. The registry therefore verifies as a single
chain: alter any record and verification fails downstream.

This repository is the deployment context for the gateway — service
code, container definitions, infrastructure blueprint, backup tooling,
and operations runbooks. It is not the full Core AI tree.

> **Security note.** This repository carries names, counts, and
> checksums — never key material. The API key referenced in
> configuration is a placeholder; the production key is injected via
> environment settings at deploy time and is never committed.

---

## Architecture

| Layer | Role |
|---|---|
| **Postgres** | Source of truth — avatar records and the chain master |
| **Disk `.md5a` sidecars** | Proof — one sealed sidecar per record; the chain rebuilds from sidecars alone, master seal byte-identical |
| **Memory** | Cache only — on restart, sleep, or redeploy the worker reloads the master from Postgres and resumes from the last `key.key.key` |

**Hash doctrine.** md5a values are chain identifiers, not security
controls. Mint, approval, payout, and collect are verified with
Secure Hash (SHA-256 + HMAC-SHA256 + salt). Tampering makes
verification fail closed.

**Lifecycle.** Records move through a single enforced state machine:

```
Draft ──Mint──▶ Minted ──Verify PASS──▶ Verified ──Activate──▶ Active
Active ──Seal──▶ Sealed ──Archive──▶ Archived ──Retire──▶ Retired
Sealed ──Authorized Unseal──▶ Active
Archived ──Authorized Restore──▶ Sealed
```

Minted identity and artifact are immutable. Verified means integrity
checks passed. Sealed is read-only. Retired is terminal. Every
transition writes an event record (actor, from/to states, artifact
hash before and after, reason, result).

## Quickstart

### Local (Docker)

```sh
docker compose up -d
```

### Render

Deploy via the Blueprint in `render.yaml`; it provisions the web
service and its Postgres database.

### Configure and verify

Set `AI_KEY` in the environment, then:

```sh
curl -H "x-ai-key: $AI_KEY" https://core-ai-md5a-gateway.onrender.com/status
```

All routes require the `x-ai-key` header.

## Instructions

1. **Deploy.** Local: `docker compose up -d`. Render: apply the
   Blueprint in `render.yaml`.
2. **Set the key.** Put your own value in the `AI_KEY` environment
   variable. Never commit a real key; the value in this repo is a
   placeholder.
3. **Check status.** `GET /status` with the `x-ai-key` header —
   confirms the service is up and reports chain standing.
4. **Add an avatar.** `POST /add` with the `x-ai-key` header and the
   avatar record; the gateway mints its chain identity and links it
   to the previous record.
5. **Verify.** `GET /verify` with the `x-ai-key` header — recomputes
   the chain; any tampered record makes verification FAIL.
6. **Back up.** Run `backup.sh`, or let the scheduled GitHub Actions
   backup do it; see `BACKUP.md`.
7. **Restore.** Replay the `.md5a` sidecars per
   `RESTORE-RUNBOOK.md`; the master seal reproduces byte-identical.

## Repository layout

| Path | Purpose |
|---|---|
| `gateway_postgres.py` | Gateway service (FastAPI) |
| `Dockerfile` | Web service image |
| `Dockerfile.automation` · `Dockerfile.cron` · `Dockerfile.watchdog` | Automation, scheduler, and watchdog workers |
| `docker-compose.yml` | Local stack |
| `render.yaml` | Render Blueprint — web service + Postgres |
| `render-cron.yaml` · `render-cron-automation.yaml` · `render-watchdog.yaml` | Scheduled jobs |
| `backup.sh` · `backup_to_s3.py` | Database and sidecar backups |
| `github-actions-backup.yml` · `github-actions-deploy.yml` | CI backup and deployment |
| `AUTOMATION.md` · `BACKUP.md` · `RESTORE.md` · `RESTORE-RUNBOOK.md` · `S3-SETUP.md` · `WATCHDOG.md` | Operations runbooks |

## Operations

- **Backups** run on schedule via GitHub Actions and the automation
  worker; see `BACKUP.md`.
- **Restore** is sidecar-first: wipe the database, replay sidecars,
  and the master seal reproduces exactly; see `RESTORE-RUNBOOK.md`.
  Restore is idempotent.
- **Watchdog** health-checks the service and redeploys on failure;
  see `WATCHDOG.md`.

## Standing

| Item | Value |
|---|---|
| Production | https://core-ai-md5a-gateway.onrender.com (auth enforced) |
| File-master | 17 avatars · master seal `628ead75…` |
| Registry | 200 minted · 166 sealed · AV-201 next (Onyx-Dragon) |
| Database | Render Postgres (free tier; export before expiry) |

## License

No license is granted by publication. All rights reserved unless a
license file is added to this repository.
