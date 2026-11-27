# The experimental evaluation engine

Phase 3. This document says what the engine measures, what each method is and
is not, how a run is made reproducible, and — at the end — exactly what has
been measured so far and what has not.

Nothing in this file is a benchmark result. The official ITC-2019 files are now
present and validated (`docs/itc2019-compatibility.md`), but no experiment has
been run on them, so every figure below is from a synthetic instance.

## Layout

```
experiments/
  config.py      declarative configuration, validated or refused
  record.py      the 79-field experiment record
  instances.py   provisioning: synthetic generation, benchmark import, induction
  methods.py     B1, B2, B3, B4 and the proposed method
  runner.py      the thirteen steps, per cell
  summarize.py   derived tables, PoER and the caveats
  cli.py         validate / plan / run / summarise
  configs/*.yaml one file per experiment
  tests/         48 tests
results/
  raw/           one JSONL file per experiment; one line per record
  summary/       derived JSON and CSV, plus a verbatim copy of the config
  logs/          the run log, flushed per line
```

The package has **no database dependency**. That is deliberate: this machine
has no PostgreSQL, Redis or Docker, and an evaluation engine that cannot run
without them would have produced no measurements at all. The backend wraps the
package (`backend/app/services/experiments`); it does not reimplement it.

The package contains **no optimisation mathematics**. Every solve, conflict
extraction, correction-set enumeration, incidence attribution and equity
aggregation is delegated to `solver/equitab_solver`, which remains the single
source of truth. Where a method needs something the solver package does not
offer — a weighted elastic objective, a pinned timetable — it is built by
adding to the model `JointModel` already produced, never by rebuilding the
formulation.

## The five methods

| key | what it is | what it is not |
|---|---|---|
| `b1_weighted_elastic` | the whole relaxable family left free, minimising a weighted count of dropped constraints | not an MCS. A minimum-**weight** relaxation need not be minimal under set inclusion. Whether it is, is **measured** (`verify_minimality`), not assumed. |
| `b2_solver_default` | the model solved with every relaxable free and **no preference** over what is dropped | not a solver repair routine. CP-SAT has **no** feasibility-repair utility — no equivalent of Gurobi's `feasRelax` or MOSEK's primal-feasibility repair — so there is no "solver default" to invoke. B2 reports what the search happened to drop. It claims no minimality and depends on search order. |
| `b3_min_cardinality_mcs` | diagnose, enumerate correction sets, take the smallest | not *the* minimum-cardinality correction set when enumeration was budget-truncated. Then it is the smallest **observed**, and `truncated` says so. |
| `b4_two_stage` | stage A solves a timetable from an instance **with the student body removed from the model entirely**; stage B pins that timetable and only then considers sectioning | not a joint solve reported as sequential. `methods._timetable_only` empties `instance.students`, so stage A cannot see a single student. |
| `proposed_mcs_owa` | two-level diagnosis → correction-set enumeration → per-student incidence → OWA at λ → selection by the combined objective | not a claim to have enumerated all correction sets, and not a claim that λ changed the outcome when only one candidate could be evaluated. Both are noted on the record. |

B1's weights are a **modelling choice**, written into every record. The
defaults are tiered after the practice Steiner et al. (CEJOR 2025) report of
pricing an additional section far above a capacity overflow. They are not
claimed to be the weights any institution uses.

### λ and the baselines

Only the proposed method has λ in its objective. Running a baseline once per λ
would produce several identical rows and invite the reader to treat a flat line
as evidence that λ does not matter for it, when in fact λ never entered it.
Baselines are therefore run **once**, with `lambda_value` recorded as **null** —
and null is not zero.

### Ablations

| key | mechanism removed | how |
|---|---|---|
| `a1_lambda_zero` | the equity term | λ fixed at 0; selection falls back to efficiency |
| `a2_raw_core` | MUS minimisation | enumeration seeded with the raw CP-SAT core, unminimised |
| `a3_sectioning_fixed` | joint re-sectioning | `z` pinned to a reference sectioning taken from the fully relaxed model, so a repair cannot move students between sections |
| `a4_two_level_disabled` | the two-level scheme | a single granularity, course and student |

A1 must declare `lambdas: [0.0]` and A4 must not list `two_level`; the config
loader refuses both otherwise, so an ablation's label cannot disagree with what
it ran.

## Reproducibility

Each run writes, beside its results:

* the configuration **verbatim** (`*.config.json`)
* the commit hash, and whether the working tree was dirty
* the environment: Python, platform, CPU count, OR-Tools version
* per instance, a **fingerprint** (sha256) covering the generator configuration
  or the file bytes **and** the infeasibility induction and its seed
* every budget that could have truncated the measurement

File names carry a UTC timestamp and the experiment id, so **a run never
overwrites a previous one**. Records are appended **per cell**, so a sweep that
is killed part-way keeps the cells it measured — losing them would bias a
results file towards the cheap cases.

## Honesty mechanics

These are enforced in code, not left to the writer:

* **A timeout is a result.** `status` is `timeout`, the record is kept, and the
  summary names how many timed out.
* **An unrepaired instance is a result.** `status` is
  `infeasible_unrepaired`.
* **A cell that raises is a result.** `status` is `error`, the message is
  recorded, and the run continues.
* **A feasible instance is a result.** `status` is
  `feasible_no_repair_needed`, and the diagnosis columns stay null.
* **Null means not measured.** Never zero — in the record, the database, the
  API, the CSV or the UI.
* `repair_verified_minimal = null` means minimality was never checked:
  **unknown, not false**.
* `truncated` and `repair_exhaustive = false` mark a budget, not an answer.
  Only `stop_reason = hitting_sets_exhausted` may set `exhaustive = true`.
* `instance_is_benchmark` is true **only** when an actual ITC-2019 file parsed
  with no problems reported by `validate_parse`. A benchmark file that is
  missing, or that `validate_parse` objects to, is **refused** rather than used
  with a warning.
* A baseline feasibility probe runs per instance. If the induction did not make
  the instance infeasible, every record for it says so.
* `summarize.caveats()` derives the qualifications from the records, and the UI
  renders them **above** the tables.

## Terminology

Kept strictly apart, as everywhere else in this project:

* **IIS** — a solver-returned infeasible subsystem
* **MUS** — minimal by **set inclusion**, not cardinality
* **minimum-cardinality conflict** — the smallest MUS; **not computed here**
* **MCS** — a minimal correction set
* **hitting set** — the dual object (Reiter 1987; Liffiton & Sakallah 2008)

---

# What has actually been measured

2 vCPU, Linux 6.8, Python 3.10.12, CP-SAT (OR-Tools) 9.15.6755. All instances
are **synthetic**. Every figure below came from a run in `results/raw/`.

## λ sweep — `lambda_sweep.yaml`

40 students, 5 courses, 10 classes, capacity tightening β = 0.55, two-level
diagnosis, 6 correction-set candidates enumerated at every λ.

| λ | \|Γ\| | Z_eff | OWA | worst γ | total γ | Gini | PoER |
|---|---|---|---|---|---|---|---|
| 0.00 | 2 | 3.0 | 0.2524 | 0.5 | 6.0 | 0.700 | 0.0 |
| 0.25 | 3 | 3.0 | 0.1427 | 1.0 | 3.0 | 0.925 | 0.0 |
| 0.50 | 3 | 3.0 | 0.1427 | 1.0 | 3.0 | 0.925 | 0.0 |
| 0.75 | 3 | 3.0 | 0.1427 | 1.0 | 3.0 | 0.925 | 0.0 |
| 1.00 | 3 | 3.0 | 0.1427 | 1.0 | 3.0 | 0.925 | 0.0 |

The equity term **does** change the selected repair: at λ = 0 it relaxes a
class limit and a room capacity on one section; from λ = 0.25 it instead denies
course C2 to three named students.

Three things about this table must travel with it.

1. **OWA falls but worst-case incidence rises**, 0.5 → 1.0, and Gini rises
   0.700 → 0.925. A decreasing-weight OWA is not the max operator: it will
   accept a higher maximum burden for a much lighter tail. This is not a
   failure of the method; it is what the chosen weight scheme does, and a paper
   that reported only the OWA improvement would be hiding it.
2. **PoER = 0 at every λ because Z_eff never moves.** The efficiency objective
   counts only time and room penalties, which are unaffected by *which* demand
   or capacity constraint is relaxed on these instances. PoER is zero because
   the efficiency measure is insensitive to the repair, **not** because equity
   came free. `summarize.caveats()` emits this automatically.
3. **Every cell is `truncated`**: enumeration stopped on
   `candidate_limit_reached`, so cardinality 2 and 3 are the smallest observed.

## Scale study — `scale_study_quick.yaml`

Proposed method, λ = 0.5. Budgets: 100 s diagnosis, 60 s repair, 25 s per
solve. β differs per size because a single β does not make every size
infeasible (probes: 20 and 40 students feasible at 0.5, infeasible at 0.45;
100 and 300 feasible at 0.8, infeasible at 0.7).

| students | granularity | status | relaxables | L1 \|MUS\| | L2 \|MUS\| | diag s | cand. | \|Γ\| | wall s |
|---|---|---|---|---|---|---|---|---|---|
| 20 | course | completed | 20 | 3 | — | 0.1 | 1 | 2 | 0.6 |
| 20 | student | completed | 56 | 13 | — | 0.3 | 3 | 3 | 5.1 |
| 20 | two-level | completed | 30 | 3 | 13 | 0.2 | 3 | 2 | 0.4 |
| 40 | course | completed | 25 | 3 | — | 0.1 | 1 | 4 | 1.8 |
| 40 | student | **infeasible_unrepaired** | 100 | 19 | — | 0.4 | 0 | — | 61.3 |
| 40 | two-level | completed | 41 | 3 | 19 | 0.4 | 3 | 4 | 1.6 |
| 100 | course | completed | 42 | 4 | — | 2.5 | 1 | 2 | 32.7 |
| 100 | student | **infeasible_unrepaired** | 336 | 55 | — | 23.6 | 0 | — | 83.6 |
| 100 | two-level | **infeasible_unrepaired** | 94 | 4 | 55 | 11.8 | 0 | — | 72.1 |
| 300 | course | **infeasible_unrepaired** | 72 | 5 | — | 86.7 | 0 | — | 151.9 |
| 300 | student | **timeout** | 964 | — | — | 100.5 | — | — | 101.0 |
| 300 | two-level | **timeout** | 188 | 5 | 0 | 101.3 | — | — | 102.0 |

Read off this table, and retained because they are the findings:

* **Course-granularity MUS size stays small and nearly constant** as the
  instance grows: 3, 3, 4, 5 across 20 → 300 students. This is the two-level
  design pillar, reproduced.
* **Student-granularity MUS size grows with the instance**: 13, 19, 55; its
  relaxable count grows 56 → 100 → 336 → 964, and at 300 students diagnosis
  exhausts its 100 s budget without isolating a conflict at all.
* **Student granularity fails first.** It produced no repair at 40 students
  already, where course and two-level finished in under 2 s.
* **Under these budgets, repair generation is the binding constraint, not
  diagnosis.** At 100 students two-level diagnosed in 11.8 s and then found no
  correction set inside its 60 s repair budget.
* At 300 students two-level completed level 1 (\|MUS\| = 5) and then timed out
  in level 2.

A timeout here means "not within 100 s of diagnosis budget". That is a weaker
statement than a timeout under `scale_study.yaml`'s 420 s budgets, which have
**not** been executed. The budget is on every record, so the two cannot be
confused.

## Method comparison

`comparison_small.yaml` — 24 students, 8 classes, β = 0.5, course granularity.
This configuration was run twice, which produced an unplanned but useful
observation recorded below the table.

| method | \|Γ\| | Z_eff | OWA | worst γ | total γ | minimal? |
|---|---|---|---|---|---|---|
| B1 weighted elastic | 2 | 6.0 | 0.1367 | 0.25 | 2.0 | verified yes |
| B2 solver default | 17 | 6.0 | 1.7906 | 2.0 | 39.0 | not checked |
| B3 min-cardinality MCS | 1 | 6.0 | 0.8500 | 1.0 | 15.0 | verified yes |
| B4 two-stage | 1 | 6.0 | 0.8500 | 1.0 | 15.0 | verified yes |
| EQUITAB (λ = 0.5) | 1 | 6.0 | 0.8500 | 1.0 | 15.0 | verified yes |

**B2 is not reproducible run to run, and the two runs show it.** Across the two
executions of this configuration every method returned identical figures except
B2, which dropped 17 constraints both times but a *different* 17: OWA 1.2215
and total γ 21.0 on the first run, OWA 1.7906 and total γ 39.0 on the second.
Both lines are kept in `results/raw/`. This is the predicted consequence of
expressing no preference over which constraints are dropped, and it is the
reason B2 is a reference point rather than a method. The table above quotes the
second run.

`comparison_medium.yaml` — the 40-student instance, β = 0.55, course
granularity:

| method | \|Γ\| | Z_eff | OWA | truncated |
|---|---|---|---|---|
| B1 weighted elastic | 2 | 3.0 | 0.6915 | no |
| B2 solver default | 20 | 3.0 | 1.5385 | no |
| B3 min-cardinality MCS | 1 | 3.0 | 0.7683 | yes |
| B4 two-stage | 1 | 3.0 | 0.7683 | yes |
| EQUITAB (λ = 0.5) | 1 | 3.0 | 0.7683 | yes |

**Two negative results here, retained deliberately.**

First, **B1 achieved a lower OWA than the proposed method on both comparison
instances** (0.137 vs 0.850; 0.691 vs 0.768). B1's weighted objective preferred
two cheap capacity relaxations over one expensive course-demand relaxation,
which happens to spread burden thinly. The proposed method, at **course**
granularity on these instances, had only **one** correction-set candidate to
choose from — `stop_reason = repeated_duplicates` — so the equity operator had
nothing to select between and coincided with B3. The equity advantage appears
only where enumeration yields several candidates, which on this instance
requires **two-level** granularity (the λ sweep above, 6 candidates). This is a
real limitation of the current enumeration at coarse granularity and is not
presented as anything else.

Second, **B2 relaxes an order of magnitude more** (17 and 20 constraints) than
any method with a preference, with correspondingly worse incidence. That is the
expected contrast and the only thing B2 is for.

## Ablations

Instance `syn_c5_s40`, β = 0.55.

| ablation | granularity | λ | \|Γ\| | Z_eff | OWA | status | wall s |
|---|---|---|---|---|---|---|---|
| A1 equity removed | two-level | 0.0 | 2 | 3.0 | 0.2524 | completed | 123.3 |
| A2 raw core | course | 0.5 | 1 | 3.0 | 0.7683 | completed | 0.8 |
| A3 sectioning fixed | course | 0.5 | 2 | 3.0 | 1.2195 | completed | 0.5 |
| A4 two-level off | course | 0.5 | 1 | 3.0 | 0.7683 | completed | 0.9 |
| A4 two-level off | student | 0.5 | — | — | — | **infeasible_unrepaired** | 61.6 |

* **A1** reproduces the λ = 0 row of the sweep exactly, which is the check that
  the ablation is the mechanism it claims to be and not a different code path.
* **A3** is the clearest ablation result: with sectioning pinned, OWA rises to
  **1.2195**, worse than every unpinned variant. Joint re-sectioning is doing
  work.
* **A4** at student granularity found no repair in 61.6 s, while course
  granularity finished in 0.9 s — the cost of removing the two-level scheme.

A4's full-budget configuration (`ablation_a4_two_level_disabled.yaml`, 240 s
budgets) is **partly** executed: its *course* cell ran and is in
`results/raw/...__abl_a4.jsonl` (\|Γ\| = 1, OWA 0.7683, 0.7 s), but its
*student* cell exceeds the 180 s step limit of this environment and was never
completed. The two A4 rows in the table above therefore come from
`ablation_a4_two_level_disabled_quick.yaml` (100 s / 60 s budgets), so that both
granularities are measured under the same budgets and are comparable with each
other.

## Not measured

Listed so no one mistakes absence for a result:

* **Every ITC-2019 experimental result.** The 36 official files are now
  present under `data/itc2019/` and have been validated: all 36 load through
  `experiments.instances.provision()`, 28 carry students, 8 do not. See
  `docs/itc2019-compatibility.md`. **No experiment has been run on any of
  them**, so there is still no benchmark result in this repository, and the
  figures above remain synthetic. `benchmark_itc2019.yaml.template` is still a
  template and still carries no result.
* **Per-student equity on 8 of the 36 official instances**, which contain no
  students at all and therefore cannot provide repair incidence. They remain
  valid timetable-only inputs.
* **`scale_study.yaml`** at its intended 420 s budgets. Only the 100 s variant
  ran.
* **`ablation_a4_two_level_disabled.yaml`** at 240 s budgets — its student
  cell only; the course cell ran.
* **QuickXplain.** Every run above used `method: deletion`. The configurations
  accept `quickxplain`; it has not been compared here, so no claim is made
  either way about it.
* **`demand_broaden` induction in an experiment.** It is implemented, tested
  and reproducible, but every experiment above used `capacity_tighten`.
* **Repeats.** Every configuration ran with `repeats: 1`, so no variance is
  reported and none should be inferred.
* **PostgreSQL, Redis and Celery end to end.** The backend experiment path was
  verified against a throwaway SQLite database with the service called
  synchronously. Celery dispatch and PostgreSQL-specific behaviour are
  unverified on this machine.
