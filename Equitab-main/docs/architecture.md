# EQUITAB architecture notes

## Why the work is asynchronous

Measured on synthetic instances (2 vCPU, CP-SAT 9.15, 2 workers):

| Students | Relaxables | Granularity | Result | Seconds |
|---|---|---|---|---|
| 40 | 144 | student | MUS of 29 | 1.5 |
| 100 | 440 | student | MUS of 53 | 14.6 |
| 300 | 1290 | student | **timeout, no MUS** | 420 |
| 300 | 105 | course | MUS of 4 | 56 |
| 300 | 196 | two-level refine | MUS of 91 | 187 |

Diagnosis is minutes, not milliseconds. It therefore belongs in a Celery task, never
in a request handler, and the UI polls for completion.

## Why granularity is a first-class parameter

CP-SAT's `SufficientAssumptionsForInfeasibility()` returned the *entire* assumption set
on every instance tested — 144/144, 440/440, 1290/1290. Zero reduction. All minimisation
work therefore falls on deletion filtering, at one solver call per relaxable constraint,
which is why the flat student-granularity approach does not scale.

Coarsening demand relaxables to one per course fixes both scalability and readability,
and conflict size stops growing with the instance (3, 3, 4 across 40 → 100 → 300
students). But a coarse repair is blunt — drop the course for everyone — while the
equity model needs per-student incidence.

So the granularity of the relaxable family controls **explanation size and repair
resolution simultaneously, and they trade against each other.** The resolution is the
two-level scheme: diagnose at course granularity, then refine to student granularity
inside the implicated courses only. `Granularity` is modelled as an enum on
`solver_runs` for exactly this reason.

## Why every measured column is nullable

A null means "the pipeline has not computed this", which is a different statement from
zero. Collapsing the two would let the interface assert a measurement that was never
taken. `fmt()` in `frontend/src/lib/utils.ts` renders null as an em dash, and
`MetricCard` greys it, so the distinction survives all the way to the pixel.

## Why raw XML is stored on the instance row

A run must be reproducible from the database alone. Keeping the verbatim file means a
result can always be traced back to the exact bytes it came from, including whichever
schema quirks `validate_parse()` flagged at the time.
