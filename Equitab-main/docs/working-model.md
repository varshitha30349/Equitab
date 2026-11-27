# Where EQUITAB lives and how it is developed

## Authoritative root

```
C:\Users\Vardh.VARDHAN_DELL\OneDrive\Desktop\KV_Capstone\Equitable
```

This folder is the only EQUITAB repository. All source, all git history and all
future changes live here. Nothing is developed in a sandbox copy.

## What this machine can and cannot do

Claude reaches this folder through a Linux VM on this computer, with the folder
mounted read/write. That VM has:

| Tool | Status |
|---|---|
| Python 3.10.12 | available |
| Node 22.23.2, npm | available |
| git, tar | available |
| pip / npm registries | reachable |
| **PostgreSQL** | **not installed** |
| **Redis** | **not installed** |
| **Docker** | **not installed** |
| `alembic` (installed during Phase 3 verification) | available |
| `frontend/node_modules` | **incomplete** — TypeScript's `lib.*.d.ts` files are missing, so `tsc` cannot run here |

### Consequences

**Can be done here, against this folder:**

- edit any source file
- run the solver test suite (71 tests, verified passing)
- run the experiment engine and produce real measurements: `python -m
  experiments.cli run --config experiments/configs/<f>.yaml` (the engine has no
  database dependency, which is why it works here)
- run the experiment test suite (48 tests) and the backend experiment tests
  (10 tests, against a throwaway SQLite file)
- apply and reverse the Phase 3 Alembic revision against a throwaway SQLite
  file, via `EQUITAB_ALEMBIC_URL`
- load all 36 official ITC-2019 instances through
  `experiments.instances.provision()` in 22 s in total, the largest in 3 s
  (see `docs/itc2019-compatibility.md`)
- exercise the API upload, store and reparse path against a throwaway SQLite
  file with `get_db` overridden (`backend/tests/test_itc2019_upload.py`)
- import the FastAPI app, enumerate routes, tables and Celery tasks
- call `/health` and `/ready` in-process
- commit to git

**Cannot be done here:**

- run PostgreSQL, so no migrations and no persistence
- run Redis, so no Celery broker and no worker
- serve the API or run the end-to-end pipeline
- `docker compose up`
- apply the **earlier** migrations to SQLite: revisions 1 and 2 use
  `sa.text('now()')`, which PostgreSQL accepts and SQLite does not. The Phase 3
  revision uses `sa.func.now()` instead, which is why it alone can be verified
  here
- typecheck or build the frontend: `frontend/node_modules` on this mount is
  incomplete. Phase 3's frontend was verified by copying `frontend/` (source
  only) into the session's cloud container, running `npm ci`, `tsc --noEmit`,
  `oxlint` and `vite build` there, and deleting the copy. No source was edited
  outside this folder

The readiness endpoint reports this honestly rather than hiding it: with neither
service present it returns `degraded`, naming `postgresql` and `redis` as down
while `ortools-cpsat` stays up. Liveness still returns `ok`, because `/health`
deliberately touches no dependency.

## Long experiment runs on this machine

Each shell step here is capped at 180 seconds, and background processes do not
survive between steps. A sweep whose cells take longer than that is run in
slices that append to one results file:

```bash
python -m experiments.cli run --config experiments/configs/lambda_sweep.yaml \
  --experiment-id lam001 --stamp 20261007T1120Z --from-cell 0 --to-cell 1
```

Reusing `--experiment-id` and `--stamp` keeps the output file names identical,
and records are appended per cell, so an interrupted slice loses at most the
cell it was in the middle of. On a machine without that cap, omit all four
flags and run the configuration in one go.

## Running the full stack

Docker Desktop on Windows is the intended path. From this folder, in PowerShell:

```powershell
copy .env.example .env      # then set POSTGRES_PASSWORD
docker compose up --build
```

| Service | URL |
|---|---|
| Web | http://localhost:8080 |
| API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |

The `api` service runs `alembic upgrade head` before starting, so the schema is
created on first boot.

## Two cautions specific to this location

**OneDrive and `node_modules`.** This folder is inside OneDrive. `npm install`
creates tens of thousands of small files; OneDrive will try to sync every one of
them. `node_modules` and `dist` are gitignored, but that does not stop OneDrive.
Exclude them from sync, or move the project outside OneDrive, before running
`npm install`.

**Git on a bridged mount.** Deleting files through the bridge is off by default,
and git needs to remove its own `index.lock` to commit. If a stale lock appears:

```powershell
del ".git\index.lock"
```

`core.fileMode false` is already set locally, so the Linux-side executable bit
does not show every file as modified.
