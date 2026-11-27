# API contract

Base path `/api/v1`. The TypeScript mirror of these types is
`frontend/src/types/api.ts`; when one changes, change both.

## Implemented

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | liveness; touches no dependency |
| GET | `/ready` | per-dependency readiness (postgres, redis, ortools) |
| GET | `/instances` | paginated instance summaries |
| GET | `/instances/{id}` | instance detail including parse warnings |
| GET | `/instances/{id}/variants` | induced variants |
| GET | `/runs` | recent solver runs, optionally filtered by variant |
| GET | `/runs/{id}` | one run |
| GET | `/diagnosis/{run_id}/conflicts` | minimal unsatisfiable subsets with members |
| GET | `/repairs/{run_id}` | minimal correction sets with members |
| GET | `/equity/{repair_id}` | OWA evaluations across λ |
| GET | `/dashboard` | aggregated pipeline state |

## Declared, returning 501 until the solver is wired

| Method | Path |
|---|---|
| POST | `/instances/synthetic` |
| POST | `/instances/upload` |
| POST | `/runs` |

A 501 carries a message naming what is missing. These endpoints do not return sample
payloads, because a frontend built against fabricated data will be wrong in ways nobody
notices until the real data arrives.

## Celery tasks

`equitab.parse_instance` · `equitab.induce_infeasibility` · `equitab.solve_variant` ·
`equitab.diagnose` · `equitab.generate_repairs` · `equitab.evaluate_equity`

Signatures are final; bodies raise `NotImplementedError`.
