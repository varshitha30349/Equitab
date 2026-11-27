# ITC-2019 experimental protocol (frozen)

**Status: FROZEN at Phase 4A.** This document is the experimental contract.
It was written *before* the benchmark matrix was run, and nothing in it may be
changed in response to a result. If a change becomes necessary, the change and
its reason are recorded here with a date, and any figure measured under the old
protocol stays labelled with the protocol it was measured under.

**FULL ITC-2019 RESEARCH MATRIX NOT RUN.** Everything below describes what will
be measured, not what has been measured.

Amended once, after the Batch 1 smoke-gate pilot: see **§18**. Execution
instructions for the frozen matrix are in `docs/benchmark-execution-runbook.md`.

---

## 1. Benchmark population

The 36 official ITC-2019 instance files in `data/itc2019/`. They are not
committed (292 MB of third-party competition data in a OneDrive-synced
repository); `data/itc2019/SHA256SUMS` pins them and `sha256sum -c SHA256SUMS`
verified **36/36 OK** at freeze time. Every record carries the file's own
SHA-256, so a result is traceable to the exact bytes it was measured against.

All 36 parse. `validate_parse` reports a warning on exactly 8 of them, and in
every case the warning is the expected "no students parsed".

Three populations are defined, and they are frozen:

| population | members | used for |
|---|---|---|
| **A — all-instance timetabling** | all **36** | RQ1, RQ5, RQ6; feasibility, diagnosis and scalability |
| **B — student equity** | the **28** instances that carry students | RQ2, RQ3, RQ4; everything per-student |
| **C — zero-student, timetable only** | the **8** below | RQ1, RQ5, RQ6 only |

Population C is `bet-sum18`, `iku-fal17`, `iku-spr18`, `lums-fal17`,
`lums-spr18`, `lums-sum17`, `tg-fal17`, `tg-spr18` — confirmed by parsing, not
assumed. **These instances are not excluded.** They are legitimate
timetable-only inputs, they stay in population A, and their per-student equity
metrics are recorded as **NOT APPLICABLE** — never as zero. `equity_applicable`
on every record states which case a row is, and the runner nulls the
per-student fields rather than letting a zero be read as "a repair that hurt
nobody".

Measured population, at freeze time:

| | students | courses | classes | rooms | distribution constraints |
|---|---:|---:|---:|---:|---:|
| 36-instance total | 225,416 | 19,846 | 52,254 | 3,622 | **56,667** |
| largest single instance | 38,437 (`pu-proj-fal19`) | 2,839 | 8,813 | 770 | 7,837 |
| smallest student-bearing | 19 (`wbg-fal10`) | 21 | 150 | 7 | 82 |

The 56,667 distribution constraints are **not enforced** (§3).

## 2. Modelled constraint subset — SUPPORTED

Time assignment; room assignment; student sectioning; room capacity; room
availability; time availability; course demand; modelled **hard** student
clash; modelled room clash; time and room penalties; diagnosis; MCS
enumeration; repair incidence; OWA equity.

The hard student clash is a **deliberate divergence from ITC-2019**, where a
clash is permitted and penalised. It is the modelling choice that makes an
over-subscribed instance genuinely infeasible and therefore gives the diagnosis
procedure something to diagnose. It is stated as an assumption, not an error.

## 3. NOT CURRENTLY ENFORCED

- ITC-2019 **distribution constraints** (56,667 of them across the benchmark);
- **room travel times**;
- `weight_distribution`;
- `weight_student` where the corresponding term is not modelled.

Consequently the benchmark is, in these exact words, used identically in
experiment metadata, this document and the paper:

> **ITC-2019 instances under the EQUITAB modeled constraint subset**

**No claim of unrestricted ITC-2019 feasibility is made.** Every benchmark
record carries `modeled_subset` and `unsupported_features`, and a note saying
so in prose.

## 4. Methods

Five, defined in `experiments/methods.py` before any result was seen. The
proposed method is `proposed_mcs_owa`.

## 5. Baselines

| | B1 weighted elastic | B2 solver-default | B3 min-cardinality MCS | B4 two-stage | Proposed |
|---|---|---|---|---|---|
| objective | min weighted count of dropped constraints | original efficiency objective only | min \|Γ\| over enumerated candidates | stage A efficiency, then stage B sectioning | (1−λ)·Z_eff + λ·OWA(γ) |
| constraint model | joint | joint | joint | **sequential** | joint |
| diagnosis | none | none | MUS + hitting sets | none | two-level MUS (course → student) |
| repair generation | elastic LP/CP relaxation | whatever search dropped | implicit hitting sets | n/a (re-solve) | implicit hitting sets |
| equity mechanism | none | none | none | none | OWA over γ at λ |
| uses MCS | no | no | yes | no | yes |
| uses OWA | no | no | no | no | yes |
| optimises Z_eff | indirectly | yes | no | stage A only | as the (1−λ) term |
| information available | full instance, elastic weights | full instance | full instance | stage A sees **no students at all** | full instance |
| minimality | verified, not assumed (skipped above 12 members → `null`, meaning unknown) | **never checked**, `null` by construction | verified | verified |

Two points of fairness that are deliberate and are not to be "corrected" later:

- **B2 is not a solver repair routine.** CP-SAT has no feasibility-repair
  utility — no `feasRelax` equivalent — so "solver default" cannot mean
  "invoke the solver's repair". B2 asserts nothing, expresses no preference
  over what is dropped, and reports what the search happened to drop. It is a
  lower-bound-of-effort reference point whose result depends on search order.
- **B4 is genuinely sequential.** Stage A solves a timetable from an instance
  with the student body *removed*; stage B pins that timetable before
  sectioning is considered. It is not a joint solve reported as sequential.

λ enters only the proposed method's objective. Baselines are run **once** with
`lambda_value` recorded as null, rather than once per λ, so that a flat line
cannot be read as evidence that λ was tested on them.

When two methods are not comparable on a metric, the metric is recorded as
**N/A**. No transformation is invented to make a column line up.

## 6. Ablations

Four, each removing exactly one mechanism:

| | removes | isolates |
|---|---|---|
| A1 `a1_lambda_zero` | the equity term (λ = 0) | equity-selection contribution |
| A2 `a2_raw_core` | MUS minimisation (raw solver core) | diagnosis contribution |
| A3 `a3_sectioning_fixed` | joint re-sectioning during repair | repair-generation contribution |
| A4 `a4_two_level_disabled` | two-level diagnosis (single granularity) | granularity contribution |

No further ablation is added in this phase.

## 7. Research questions

**RQ1** Can EQUITAB identify minimal relaxations that restore feasibility?
**RQ2** How does MCS-based repair compare with weighted-elastic and
solver-default relaxation?
**RQ3** Does OWA-based equity selection reduce worst-case student conflict
burden compared with efficiency-only selection?
**RQ4** What is the computational cost of student-level versus course-level
diagnosis?
**RQ5** How does the hybrid exact overlap encoding affect model-construction
scalability?
**RQ6** What limitations does the modelled ITC-2019 subset introduce?

These are not to be broadened.

## 8. Primary metrics

Frozen. **They are not replaced after results are seen.**

**Diagnosis** — feasibility status; diagnosis time; solver calls; MUS size;
MUS validity (`mus_verified_infeasible`); MUS subset-minimality
(`mus_verified_subset_minimal`); MCS count; MCS cardinality; MCS sufficiency
(`repair_verified_feasible`); MCS minimality (`repair_verified_minimal`);
enumeration completeness (`repair_exhaustive`, `repair_stop_reason`).

**Repair** — `efficiency_value` (Z_eff); `relaxation_magnitudes`;
`selected_cardinality`; `repair_verified_feasible`; `repair_seconds`.

**Equity** (population B only) — γ_s via `incidence_vector_sha256`;
Σγ `total_incidence`; Θ₁ `theta_1` / `worst_incidence`; `owa_value`; `gini`
(secondary); `affected_students`; `poer_value` with `poer_status`.

**Scalability** — `model_variables`; `model_constraints`;
`overlap_constraints`; `build_seconds`; `peak_rss_mb`; `solve_seconds`;
`timed_out`; `status`; `overlap_encoding`; `diagnosis_granularity`.

A null means *not measured*. It never means zero. `repair_verified_minimal =
null` means unknown, not false.

## 9. Optimality language

The vocabulary is frozen in `experiments/record.py` and the label is **derived**
from the enumeration outcome by `selection_basis()`, not asserted by a method:

| label | when |
|---|---|
| `proven_minimum_cardinality` | reserved; no current method establishes it |
| `best_of_exhaustive_enumeration` | enumeration closed **and** nothing truncated |
| `best_among_enumerated_candidates` | anything else with ≥2 candidates |
| `single_candidate_no_choice_made` | exactly one candidate — the equity operator had nothing to choose between |
| `no_repair_selected` / `not_applicable` | no selection |

There is no path through `selection_basis()` that returns a proven-optimality
label from a truncated or non-exhaustive enumeration. Where the enumeration was
incomplete the result is described as **"best among enumerated candidates"**,
never as globally optimal. `repair_stop_reason` carries the enumerator's own
word (`hitting_sets_exhausted`, `repeated_duplicates`, budget, timeout).

Terminology stays distinct throughout: **IIS**, **MUS** (minimal by set
inclusion), **minimum-cardinality conflict** (not computed), **MCS**, **hitting
set**.

## 10. Resource limits

One policy for all methods. Any deviation must be recorded on the record with
its reason.

| limit | value | field |
|---|---|---|
| per-instance solve | 60 s | `solve_time_limit_seconds` |
| per-solver-call | 30 s | `call_time_limit_seconds` |
| per-instance construction | 600 s | `construction_time_limit_seconds` |
| diagnosis budget | 900 s | `diagnosis_budget_seconds` |
| repair budget | 600 s | `budget_seconds` |
| MCS candidates | 5 | `max_candidates` |
| duplicate patience | 3 | `duplicate_patience` |
| workers | 2 | `workers` |
| memory | recorded, not enforced in-process | `memory_limit_mb`, `env.total_memory_mb` |

These are the configuration defaults; the value actually used is written onto
every record, so a limit cannot be changed silently between cells.

## 11. Reproducibility fields

Every record carries: `experiment_id`, `record_id`, `config_name`,
`commit_hash` (plus a note when the tree was dirty), `env.python_version`,
`env.ortools_version`, `env.platform`, `env.cpu_count`, `env.total_memory_mb`,
`env.pythonhashseed`, `pythonhashseed`, `memory_limit_mb`, `seed`,
`instance_file`, `instance_fingerprint` (sha256), `instance_source`,
`benchmark`, `benchmark_population`, `method`, `ablation`, `overlap_encoding`,
`diagnosis_granularity`, `diagnosis_method`, `lambda_value`, `owa_scheme`,
`attribution_constants`, `elastic_weights`, every budget above, `workers`,
`run_index`, `repeats`, `started_at`, `finished_at`, `wall_seconds`.

Timestamps alone are **not** treated as reproducibility information.

## 12. Overlap encoding

The proposed method and the whole frozen matrix are measured under
`overlap_encoding="hybrid"`, set once per experiment in the configuration and
written onto every record. It is not switched per experiment or per method.

The solver's own default remains `"pairwise"` — the encoding is an
experiment-level choice, stated, not inherited. `pairwise` and `arithmetic`
remain available and are used only for the controlled formulation/scalability
comparison behind RQ5, where the encoding is the independent variable.

## 13. Zero-student handling

Population C stays in the benchmark. On those rows:
`equity_applicable = false`; `total_incidence`, `worst_incidence`,
`mean_incidence`, `theta_1`, `gini`, `owa_value`, `affected_students` and
`incidence_vector_sha256` are **null**, and a note records why. Diagnosis,
repair and scalability metrics are recorded normally.

## 14. Statistical reporting policy

`repeats = 1` for the main benchmark, as the current protocol already has it.
With one run per cell, **no dispersion statistic is reported** — no standard
deviation, no confidence interval, no significance test — because a single
observation supports none of them. Differences are reported as the observed
differences they are.

If repeated runs are introduced later, that decision is pre-registered here,
with its reason and its repeat count, **before** the runs are seen.

**A caveat the Phase 4A validation runs exposed, recorded before the matrix is
run.** When a cell's solve hits its time limit without proving optimality, the
reported efficiency and equity figures are those of the incumbent CP-SAT
happened to hold at the cut-off. Two validation runs of B1 on `wbg-fal10`
differing only in their solve limit returned Θ₁ = 10.33 and Θ₁ = 13.60. So for
any cell whose `solution_status` is not `OPTIMAL`, the equity and efficiency
numbers are incumbent-dependent and are reported as such; they are not treated
as properties of the method. `solution_status` and `optimality_gap` are on every
record precisely so this can be checked per row rather than assumed.

Aggregates across instances report the number of instances contributing, and
any instance that timed out or errored is counted in the denominator, not
dropped from it.

## 15. Failure and timeout policy

A timeout is a result. An infeasible case is a result. A partial MCS
enumeration is a result. Every one of them is recorded and reported.

- Construction or solve exceeding its limit → `status = timeout`,
  `timed_out = true`, partial metrics kept.
- An exception → `status = error` with `error_message`; the cell is not retried
  to obtain a better outcome.
- Records are appended per cell with `flush()` + `fsync()`, so a killed run
  keeps the cells it had already measured.
- An instance that fails is **not silently excluded**; it appears in the
  results with its failure mode.

## 16. Integrity rules

1. No fabricated numbers. No placeholder presented as a result.
2. No ITC-2019 claim without the actual file, verified by SHA-256.
3. Baselines are fixed before results are seen and are not redesigned after.
4. Metrics are fixed before results are seen and are not replaced after.
5. Negative and inconvenient results are retained and reported.
6. Synthetic instances are development validation only, never a paper
   benchmark finding.
7. Unsupported ITC constraints are never treated as enforced.
8. An incomplete enumeration is never described as optimal.
9. Terminology stays precise: IIS / MUS / minimum-cardinality conflict / MCS /
   hitting set.
10. The model is not redefined to make an instance run.
11. Every experimental restriction is recorded on the record, not only in prose.

## 18. Protocol amendment after the Batch 1 smoke gate

**Amended 2026-10-08, after the Phase 4B smoke gate and before any matrix was
run.** The amendment is recorded here rather than applied silently. Everything
in §1–§17 above stands; this section adds what §1–§17 left unspecified and
changes one default, with the reason and the evidence for each.

**Batch 1 is pilot evidence, not final benchmark evidence.** It did not
complete: 2 of 324 planned cells were measured. Its two records are preserved
permanently and are not part of any benchmark claim.

### 18.1 Pilot findings that forced the amendment

All MEASURED, hybrid encoding, every relaxable asserted, 60 s probe limit, on
the official files exactly as distributed with **no** induction:

| instance | students / classes | probe | note |
|---|---|---|---|
| `wbg-fal10` | 19 / 150 | **FEASIBLE** | nothing to diagnose |
| `pu-cs-fal07` | 2,002 / 174 | **FEASIBLE** | nothing to diagnose |
| `muni-fsps-spr17c` | 395 / 650 | **INFEASIBLE** | solver core = **2,603** keys = *every* relaxable |
| `yach-fal17` | 821 / 417 | **UNKNOWN** | feasibility unsettled in 60 s |

Reading, stated conservatively: dropping the 56,667 unenforced distribution
constraints evidently leaves instances satisfiable often enough that an
un-induced benchmark cannot exercise repair at all. Four probes do not
establish a rate over 36 instances, and none is claimed.

### 18.2 Infeasibility induction — pre-registered, fixed

```
induction        capacity_tighten
beta             0.9          (FIXED; identical for every instance and method)
seed             0
```

- **Not adaptive.** β is never tuned per instance and never raised until an
  instance becomes infeasible. One β, pre-registered, for the whole batch.
- An instance still feasible after induction is recorded
  `feasible_no_repair_needed` and the batch continues. Feasibility unsettled
  within the probe budget is recorded `UNKNOWN`. Both are results.
- **Provenance of the value:** β = 0.9 is the value already written in
  `configs/benchmark_itc2019.yaml.template`, which predates the pilot. That is
  its only justification — historical precedent in this repository. The pilot
  did **not** show β = 0.9 to be optimal, well-conditioned, or preferable to
  any other value, and no such claim is made.
- **What the induction is.** An experimental device that creates controlled
  infeasibility under the EQUITAB modeled constraint subset, so that repair
  strategies have something to repair and can be compared on identical inputs.
  It is **not** a property of the original ITC-2019 problem and not a claim
  about it. An induced row is described as

  > an ITC-2019 instance under the EQUITAB modeled constraint subset with
  > capacity-tightening induction β = 0.9

  never as "ITC-2019 infeasible". `induction_beta`, `pre_induction_status` and
  `post_induction_status` are on every record so both sides are visible.
- **Fairness.** The induction is applied once, before method comparison. B1,
  B2, B3, B4 and the proposed method then operate on the **same** induced
  instance. No method selects its own β or receives different induced
  constraints.

### 18.3 Diagnosis granularity — primary changed to two-level

| | strategy | purpose |
|---|---|---|
| **PRIMARY** | `two_level` | RQ1, RQ2, RQ3 |
| **SECONDARY CONTROL** | `course` | RQ4 only |

Reason: course-level deletion filtering can become computationally infeasible
when the initial relaxable core is large. On the pilot's one infeasible
instance, `muni-fsps-spr17c`, the solver returned a core of **2,603** members —
the entire relaxable set. Deletion filtering costs one solve per member at up
to 30 s, so the frozen 900 s diagnosis budget covers roughly 30 of 2,603 and
every diagnosis-bearing cell there is a guaranteed TIMEOUT.

**Two-level is not claimed to be superior.** Whether it helps is exactly what
RQ4 measures, which is why the course-level control runs the same instances,
induction, methods, λ values and limits and differs only in granularity. The
two experiments are separate results files and are **never pooled**.

If two-level diagnosis fails or times out, that is reported as such. There is
**no silent fallback to course-level**: two-level's own level 1 is
course-granularity by construction, so `diagnosis_level2_reached` is recorded
to distinguish a completed two-level diagnosis from one that stopped after
level 1, and `check_batch_integrity` fails a file that mixes granularities.

### 18.4 RQ alignment (RQ1–RQ6 unchanged)

- **RQ1** — whether EQUITAB identifies minimal conflict structures and repairs
  **under the controlled infeasibility induction**.
- **RQ2 / RQ3** — repair strategies compared **on the same induced instances**.
- **RQ4** — explicitly course-level versus two-level diagnosis.
- RQ5, RQ6 unchanged. No question added or broadened.

### 18.5 Protocol versus execution host

These are now separate concerns, and conflating them was what made Batch 1
unrunnable.

- **PROTOCOL** — the frozen policy in this document. Unchanged by hardware.
- **EXECUTION HOST** — the machine that runs the matrix, recorded per record
  via `env` (platform, CPU count, total memory) and `commit_hash`.

The authoring session's host cannot run the matrix: 2 CPUs, 3,915 MB RAM, and a
**180 s ceiling per shell call** with no surviving background processes. The
cheapest measured cell — smallest student-bearing instance, a baseline with no
diagnosis — took **145.8 s**, and `muni-fsps-spr17c` alone peaked at 3,062 MB
of the available 3,915 MB while the benchmark reaches 8,813 classes. The matrix
is 576 cells across three pre-registered configurations and must run on a
persistent host; see `docs/benchmark-execution-runbook.md`.

**Resource limits are unchanged by this amendment** (§10). They are not raised
because an instance times out. A later hardware change is recorded as an
execution-host change, never as a protocol change.

### 18.6 Pre-registered configurations

| file | cells | purpose |
|---|---:|---|
| `configs/benchmark_itc2019_repair_two_level.yaml` | 252 | PRIMARY; 28 student-bearing, induced β=0.9, two-level |
| `configs/benchmark_itc2019_repair_course_control.yaml` | 252 | RQ4 control; identical but course-level |
| `configs/benchmark_itc2019_timetable_only.yaml` | 72 | 8 zero-student, **no** induction, equity N/A |

The zero-student configuration carries no induction deliberately: capacity
tightening acts on student demand, and these instances have no students, so
inducing there would be a no-op presented as a treatment.

### 18.7 An open provenance item

`frontend/package-lock.json` carries a four-line modification — its own
`name`/`version` mirror fields moving from `frontend@0.0.0` to
`equitab-frontend@0.1.0`, matching the tracked, unmodified
`frontend/package.json`. No dependency, version or integrity hash changed. It
was not produced by the experiment work and its author is unknown, so it has
been left untouched rather than reverted or committed.

While it stands the working tree is dirty, so **every record measured now
truthfully carries the tracked-dirty note and cannot claim a clean commit**,
which §11's traceability requirement needs. It must be resolved — committed or
restored by whoever owns it — **before** the matrix is run.

## 17. Protocol validation runs

Phase 4A ran **protocol validation only** — one small student-bearing instance
and one zero-student instance — to check that each method loads, each record
serialises, each metric maps, each status is represented, provenance is
captured, zero-student handling works, the hybrid encoding is selected, and no
truncated enumeration is labelled optimal.

**Those runs are not research results and are not written to the results
directory.**
