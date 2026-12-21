# Career Intel handover (2026-12-21)

The full handover packet is a document the previous owner shares with you: "Career Intel: Handover Packet"
(https://claude.ai/artifact/Y4Ck94NxCeCNYx7E33wV5A, private until shared; ask for an exported copy if you cannot
open it). This file is the short version that travels with the code.

## What you receive
1. This repo (code, tests, documentation, operating rules, decisions, backlog, audits, scheduled-task prompts).
2. A handover bundle from the previous owner's Mac, `handover_2026-12-21/`:
   - `career-intel.bundle` — full git history (`git clone career-intel.bundle career-intel`)
   - `db-latest.sql.gz` — database backup (the previous owner's profile and CV text, postings, derived peer data,
     scores, usage log, a salted password hash)
   - `env.txt` — the environment file WITH secret keys (Anthropic, Voyage, token secret, invite codes)
   - `inbox/` — collector request files and lock
   - `launchd/` — the three background-job definitions, and the generated keepalive / update scripts
   - `MANIFEST.txt` — file list with sizes and checksums
   The bundle holds secrets and personal data in plain form. Move it over a private channel only, and rotate the keys
   once you are running.

## Read in this order
1. `README.md` — what the app is, how to run it, tests.
2. `docs/model.md` sections 0, 3b, 3c, 3d — how scoring works, known limits, the failed validation, job fit.
3. `ops/steward.md` — who may change what; `ops/decisions.md` — owner decisions; `ops/backlog.md` — ranked open work.
4. The newest file in `ops/audits/`.
5. `docs/job-data.md` and `docs/plan-peer-data-and-job-fit.md`.

## Set up (macOS, Docker Desktop, git, Ollama)
1. Clone the repo to `~/career-intel`.
2. Copy `env.txt` to `~/career-intel/.env` (or fill `.env.example`; `JWT_SECRET` must not be the default).
3. `ollama pull <model named in OLLAMA_EMBED_MODEL>`.
4. Copy `db-latest.sql.gz` into `backups/` and run `./scripts/db-import.sh backups/db-latest.sql.gz`
   (or start empty: `docker compose up --build -d` then `docker compose exec api python -m app.seed`).
5. Copy the bundle's `inbox/` into `~/career-intel/inbox/`.
6. Check: http://localhost:8080 ; `curl localhost:8000/api/version` ; `curl 'localhost:8000/api/health/status?days=7'`.
7. `./scripts/always-on.sh` for unattended running (keepalive, 05:30 update with backup and health publishing).
8. Public address: your own Tailscale Funnel or tunnel to port 8080; update `netlify.toml` and `CORS_ORIGINS`.
9. Give the host's git push access to the repo (the daily health file is committed from the host).
10. Shut down the old copy (`docker compose down`, `./scripts/always-on.sh --remove` on the old Mac).
11. Re-create the scheduled tasks from `ops/prompts/steward_audit.md` and, only after deciding on LinkedIn
    collection, `ops/prompts/hire_collector.md`.

## Data and privacy rules (in force)
- Peers are stored as derived values only: no names, profile addresses, photos, emails or raw profile text.
- Users' data is private per user; custom roles need admin approval before any collection; paid actions have daily
  limits; `peer_use_consent` exists, is off, and nothing uses it.
- Secrets live only in `.env` on the host.
- LinkedIn: the collector reads public career text through one signed-in personal account with an automated browser,
  read-only. LinkedIn's User Agreement prohibits automated profile access; the previous owner chose to continue at
  personal scale (ops/decisions.md, 2026-11-13). A review on 2026-11-17 found the method cannot be scaled or used for
  a public product. Decide before turning it on: `PEER_COLLECTION=false` stops requests.
- Never publish the front end from the app folder (it holds database backups); use a clean copy of tracked files.

## State at handover
- Health green (22 checks), 171 tests, CI green. Model v3.8; job fit v1 live, v2 behind `FIT_VERSION`.
- The peer score measures resemblance to role holders; a check on 99 hires found it does not identify hires into top
  employers (docs/model.md 3c). 212 holders are now read at hire; the check has not been re-run.
- Open decisions and known issues: see the packet document and `ops/backlog.md`.
