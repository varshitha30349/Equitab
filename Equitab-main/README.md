# EQUITAB

**Equitable Conflict Repair for Academic Scheduling**

A research platform for *Equitable Conflict Repair in Joint Course Timetabling and
Student Sectioning: A Minimal-Correction-Set Approach*.

When a joint timetabling and sectioning instance is infeasible, feasibility must be
purchased by relaxing something — and the choice of what to relax distributes a burden
across the student population. Established practice makes that choice through penalty
weights that encode institutional cost and leave the distribution over students
unmeasured. EQUITAB computes minimal conflicts explicitly, derives the complete space
of admissible minimal repairs from them, measures per-student incidence, and selects
among repairs by an explicit equity criterion.

---

## Architecture

```
equitab/
├── frontend/     React 19 · TypeScript · Vite · Tailwind · TanStack Query · Recharts
├── backend/      FastAPI · Pydantic v2 · SQLAlchemy 2 · Alembic · Celery
├── solver/       OR-Tools CP-SAT research package (joint model, diagnosis, MCS, equity)
├── experiments/  experimental evaluation engine: methods, runner, configs
├── results/      raw JSONL records, derived summaries and run logs
├── docker/       Dockerfiles and nginx config
├── docs/         design notes
├── scripts/      dev.sh, check.sh
└── tests/        Playwright end-to-end suite
```

### Request flow

```
browser ──► nginx / vite proxy ──► FastAPI ──► PostgreSQL
                                      │
                                      └──► Redis ──► Celery worker ──► solver (CP-SAT)
```

Diagnosis has been measured in minutes on realistic instances, so it never runs inside
an HTTP request. The API enqueues work; the worker executes it and writes results; the
UI polls.

### Domain model

| Table | Holds |
|---|---|
| `instances` | an uploaded or generated instance, with its raw XML for reproducibility |
| `instance_variants` | an instance after controlled infeasibility induction |
| `solver_runs` | one pipeline stage execution, with solver identity, version, threads, limit and seed |
| `conflicts` / `conflict_members` | a minimal unsatisfiable subset and its constraints with provenance |
| `repair_candidates` / `repair_members` | a minimal correction set |
| `incidence_records` | per-student repair burden under one candidate |
| `equity_evaluations` | an OWA evaluation at one λ, with the attribution constants used |

### A rule the whole stack follows

**A value that has not been computed is `null`, and renders as `—`.** It is never a
zero, never a sample, never a placeholder figure. Endpoints that would require the
solver return `501` with an explanation rather than inventing a response. This is a
research tool; a fabricated number in the interface is worse than an empty one.

---

## The user manual (distributed separately)

A complete project and user manual is published as a standalone PDF:

**`EQUITAB_Project_and_User_Manual.pdf`**

It covers the problem statement, the research objectives and mathematical
formulation, the architecture, every page of the interface, cloning and
installing from this repository, MySQL, broker and Celery configuration,
the solve → diagnosis → repair → incidence → equity workflow step by step
with screenshots, developer and API guidance, troubleshooting, the testing
evidence, and the licensing and security warnings.

**It is deliberately not committed to this repository** — it is a
distributable document, and a binary that is regenerated whenever the
application changes does not belong in source control. Obtain it from the
author directly, or from this repository's
[Releases](https://github.com/Vardhan39/Equitab/releases) page if a release
has been published.

Everything in the manual that concerns setup is also in
[docs/installation.md](docs/installation.md), which is in this repository and
is the version kept in step with the code.

---

## Local setup

**Full instructions, including Windows, are in [docs/installation.md](docs/installation.md).**
This is the short version.

Four parts have to be running before the pipeline computes anything: MySQL,
a Redis-compatible broker, the API, and a Celery worker. The interface loads
without the broker and worker and will say so plainly, but no solve,
diagnosis, repair or equity job will execute.

### Option A — Docker Compose (everything)

```bash
cp .env.example .env          # then set MYSQL_PASSWORD and MYSQL_ROOT_PASSWORD
docker compose up --build
```

| Service | URL |
|---|---|
| Web | http://localhost:8080 |
| API | http://localhost:8001 |
| API docs | http://localhost:8001/docs |

The bundled MySQL listens on **3307**, not 3306, so it cannot collide with a
MySQL you already run. The `api` service runs `alembic upgrade head` before
starting, so the schema is created on first boot.

### Option B — run the parts directly

Requires MySQL 8 and a Redis-compatible broker reachable locally. On Windows,
see [docs/installation.md](docs/installation.md) §4 for the broker.

```bash
cp .env.example .env          # set MYSQL_* for your server

python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt

(cd backend && alembic upgrade head)
python scripts/set_owner_password.py --new-secret   # the API fails closed without this

# three shells
(cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8001)
(cd backend && celery -A app.workers.celery_app worker --loglevel=info)
(cd frontend && npm install && npm run dev)
```

The Vite dev server proxies `/api` to `http://127.0.0.1:8001`, so the browser
talks to a single origin and no CORS configuration is needed in development.
Port 8001 rather than 8000: 8000 is so often already taken that a proxy
pointed at it can answer 200 with another application's JSON, which is far
harder to notice than a refused connection.

### Windows

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
powershell -ExecutionPolicy Bypass -File scripts\verify_installation.ps1
powershell -ExecutionPolicy Bypass -File scripts\start_windows.ps1
powershell -ExecutionPolicy Bypass -File scripts\stop_windows.ps1
```

`verify_installation.ps1` is read-only and reports PASS, FAIL or SKIP per
check. A check it could not perform is reported as SKIP, never as PASS.

---

## Environment variables

Defined once in `app/core/config.py`; every value is overridable. Copy
`.env.example` to `.env`. **No secret is committed, and `.env` is gitignored.**

Two files are read, in this order: `./.env`, then `./backend/.env` — and the
second one **overrides** the first. Most installations should not have a
`backend/.env` at all; a stale one is the usual reason a setting appears to be
ignored.

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | selects logging verbosity and SQL echo |
| `DEBUG` | `true` | verbose logging |
| `MYSQL_HOST` / `PORT` / `USER` / `PASSWORD` / `DB` | `127.0.0.1` / `3306` / `equitab` / — / `equitab` | database connection; 3307 for the bundled container |
| `REDIS_HOST` / `PORT` / `DB` | `127.0.0.1` / `6379` / `0` | Celery broker and result backend |
| `AUTH_OWNER_USERNAME` | `owner` | the single owner account |
| `AUTH_OWNER_PASSWORD_HASH` / `AUTH_SECRET_KEY` | — | argon2id hash and JWT signing key; **the API answers 503 on every protected route until both are set** |
| `CORS_ORIGINS` | `http://localhost:5173,…` | comma-separated allowed origins; `localhost` and `127.0.0.1` are different origins |
| `API_PORT` | `8001` | documented local API port |
| `MAX_ACTIVE_JOBS` | `8` | ceiling on concurrent interactive jobs |
| `SOLVER_TIME_LIMIT_SECONDS` | `60` | per-solve CP-SAT limit |
| `SOLVER_WORKERS` | `2` | CP-SAT search workers |
| `DIAGNOSIS_BUDGET_SECONDS` | `900` | ceiling on a whole diagnosis |
| `CELERY_CONCURRENCY` | `2` | worker processes |
| `VITE_API_BASE_URL` | `/api/v1` | frontend API base (build-time) |

`REDIS_HOST` is `127.0.0.1` rather than `localhost` deliberately: on a machine
with IPv6, `localhost` resolves to `::1` first, and while `redis-py` falls back
to IPv4, kombu — which Celery publishes through — does not. The symptom is an
API reporting redis healthy while every enqueue fails.

The operational ceilings above apply to interactive API jobs only. They do not
touch the frozen experiment budgets in `experiments/configs`, which the runner
reads directly.

---

## Development commands

| Command | Does |
|---|---|
| `./scripts/check.sh` | everything CI runs: typecheck, build, backend tests, solver import |
| `./scripts/dev.sh` | start backend, worker and frontend together |
| `cd frontend && npm run dev` | Vite dev server on :5173 |
| `cd frontend && npm run typecheck` | strict TypeScript, no emit |
| `cd frontend && npm run build` | production bundle |
| `cd backend && python -m pytest -q` | API tests |
| `cd backend && alembic revision --autogenerate -m "msg"` | new migration |
| `cd backend && alembic upgrade head` | apply migrations |
| `cd tests && npm run install-browsers && npm test` | Playwright end-to-end |
| `python -m pytest solver/tests -q` | solver suite (71 tests) |
| `python -m pytest experiments/tests -q` | experiment engine suite (48 tests) |
| `python -m experiments.cli validate --config experiments/configs/<f>.yaml` | check a configuration without running it |
| `python -m experiments.cli plan --config experiments/configs/<f>.yaml` | list the cells it would run |
| `python -m experiments.cli run --config experiments/configs/<f>.yaml` | execute an experiment |
| `python -m experiments.cli summarise --raw results/raw/<f>.jsonl` | re-aggregate a results file |

---

## Design system

Tokens live in `frontend/src/index.css` as HSL triples so Tailwind opacity modifiers
work; semantic names are mapped in `tailwind.config.js`.

| Role | Hex |
|---|---|
| Primary / navy | `#0B1220` |
| Deep blue | `#173B67` |
| Electric blue | `#2563EB` |
| Cyan | `#06B6D4` |
| Purple | `#7C3AED` |
| Success | `#10B981` |
| Warning | `#F59E0B` |
| Danger | `#EF4444` |
| Background | `#F8FAFC` |
| Surface | `#FFFFFF` |
| Border | `#E2E8F0` |
| Ink / muted ink | `#0F172A` / `#64748B` |

Inter for interface text, JetBrains Mono for identifiers, solver statistics and any
measured value — the `.numeric` utility also applies tabular figures so columns align.

**Chart palette.** The categorical order is `#2563EB → #06B6D4 → #7C3AED → #DB2777`,
assigned in fixed order and never cycled. It was checked with a colour-vision
validator: lightness band and chroma floor pass, worst adjacent CVD separation ΔE 19.3
(protan) / 17.0 (tritan), normal-vision floor ΔE 23.3. Cyan sits at 2.36:1 against the
surface, below the 3:1 threshold, so marks drawn in it carry direct value labels — that
is why `ConflictFamilyChart` labels every bar. Status colours are reserved for state
and are never reused as a series colour.

---

## Current status

Phase 3 — experimental evaluation engine. Phases 1 and 2 (foundation, then
solver ↔ API integration) are in place: every Celery task has a body, the
pipeline runs end to end, and the solver package is the single source of truth
for all optimisation logic.

**Built and exercised:**

- the joint CP-SAT model with an assumption layer over four relaxable families
- reproducible infeasibility induction, minimal unsatisfiable subsets by
  deletion filtering or QuickXplain, and the two-level diagnosis scheme
- minimal correction sets by implicit hitting sets, with minimality verified
- per-student repair incidence and the OWA equity model, with PoER
- five experimental methods (B1, B2, B3, B4 and the proposed method), four
  ablations, a λ sweep and a scale study, with real measurements in `results/`
- 129 tests: 71 solver, 48 experiment engine, 10 backend experiment

**Not done:**

- the 36 official ITC-2019 files are present and validated — all 36 load, 28
  carry students, 8 contain none (`docs/itc2019-compatibility.md`) — but **no
  experiment has been run on them**, so there is still no benchmark result of
  any kind
- EQUITAB does not enforce ITC-2019 distribution constraints (56,667 in the
  official data, 42,971 of them required) or room travel times, so no
  unrestricted ITC-2019 feasibility claim is made
- QuickXplain has not been compared against deletion filtering in an experiment
- every experiment ran with `repeats: 1`, so no variance is reported
- PostgreSQL, Redis, Docker and Celery dispatch are unverified on the
  development machine, which has none of them

`docs/experiments.md` lists every figure that has been measured and, at the end,
everything that has not. `docs/working-model.md` records what this machine can
and cannot do.

---

## Research integrity rules

These bind the code as much as the paper.

1. No fabricated experimental results. No number appears that was not measured.
2. The novelty claim stays narrow. Joint sectioning, fairness in timetabling, and MCS
   for scheduling infeasibility each already exist in the literature; the contribution
   is their intersection on this problem, plus repair incidence as an objective.
3. Minimal unsatisfiable subsets, minimum-cardinality conflicts, irreducible
   inconsistent subsystems and minimal correction sets are four different things and
   are not used interchangeably.
4. Attribution constants are stated assumptions, exposed as parameters and persisted
   with every evaluation so sensitivity can be reported.
5. When correction-set enumeration is budget-truncated, any optimality claim is
   relative to the candidates generated and must be phrased that way.
6. Synthetic-instance results are development checks, never paper findings.
7. The student clash constraint is **hard** here, where ITC-2019 makes it soft and
   penalised. That divergence is what makes an over-subscribed instance genuinely
   infeasible, and it is stated wherever the model is described.
8. A timeout, an infeasible-and-unrepaired case, a partial enumeration and a
   cell that raised are all **results**. They are recorded, retained and
   counted in every aggregate. Filtering them out would bias each comparison
   towards the cheap cases.
9. A null means **not measured**. It is never rendered or exported as a zero,
   anywhere in the stack. `repair_verified_minimal = null` means minimality was
   never checked: unknown, not false.
10. Negative results are kept. `docs/experiments.md` reports, among others,
    that B1 achieved a lower OWA than the proposed method at course granularity
    on both comparison instances, that B2's output is not reproducible run to
    run, and that PoER is zero only because the efficiency objective is
    insensitive to the repair on these instances.
#   E q u i t a b  
 