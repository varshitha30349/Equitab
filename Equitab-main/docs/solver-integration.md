# Solver integration audit

Written before any code changed, from a direct reading of `solver/equitab_solver/`.
It records what the preserved research package already does, what the application needs
from it, and what must not be touched.

---

## 1. What the preserved solver already does

1,262 lines across five modules. All of it works and has produced measured findings.

### `instance.py` (404 lines) — data model and ITC-2019 parser

| Type | Purpose |
|---|---|
| `TimeAssignment(days, start, length, weeks, penalty)` | one admissible time pattern; `.overlaps(other)` requires week **and** day **and** slot-interval intersection — all three |
| `RoomOption(room_id, penalty)` | one admissible room for a class |
| `Room(id, capacity, unavailable, travel)` | `.is_available_for(t)` |
| `Klass(id, limit, times, rooms, parent, subpart_id, config_id, course_id)` | a schedulable class; `.needs_room` |
| `Subpart` / `Config` / `Course` | the ITC-2019 course hierarchy |
| `Distribution(type, required, class_ids, penalty)` | distribution constraints (parsed, not yet modelled) |
| `Student(id, course_ids)` | requested courses |
| `Instance` | the whole problem plus derived structures |

Derived structures that matter for scale:

- `Instance.eligible_classes(student_id)` → `C_s`. Student variables exist only here.
  Declaring them for all (student, class) pairs would give `|S|·|C|` ≈ 10⁸ binaries.
- `Instance.conflict_pairs()` → `P`, the co-eligible class pairs. Only these can
  produce a student clash, so only these get clash constraints.
- `Instance.summary()` → the cardinalities the API stores on the instance row.

Module-level functions: `parse_xml(path) -> Instance`, `validate_parse(inst) -> List[str]`.

`validate_parse` is the honest-failure mechanism. It returns an empty list only when the
ITC-2019 schema assumptions actually held; otherwise each entry names a specific
mismatch (classes with no `<time>`, missing `limit`, dangling room/course/parent
references). **The schema has still never been checked against a real ITC-2019 file** —
itc2019.org was unreachable — so this validator is the only thing standing between us
and silently misreading a benchmark instance.

### `model.py` (443 lines) — joint CP-SAT model with the assumption layer

`JointModel(inst, hard_clash=True, demand_granularity="student"|"course", restrict_to=None)`

Constraints built (numbering as in the paper / Rappos et al. 2022):

| | Constraint | Relaxable |
|---|---|---|
| C1 | exactly one time per class | no |
| C2 | exactly one room where applicable | no |
| C3 | one class per subpart of the chosen configuration | **yes** — `course_demand` |
| C4 | parent-class implication | no |
| C5 | one configuration per requested course | no |
| C6 | class enrolment limit | **yes** — `class_limit` |
| C7 | room unavailability | **yes** — `availability` |
| C8 | no two classes in one room at one time | no (physical impossibility) |
| CAP | enrolment ≤ capacity of the assigned room | **yes** — `room_capacity` |
| OVL | overlap indicator linking `q` to `x` | no |
| CLH | student clash — **hard** | no |

Public surface:

- `.x[(class_id, time_idx)]`, `.y[(class_id, room_id)]`, `.z[(student_id, class_id)]`,
  `.Z[(student_id, config_id)]`, `.q[(c1, c2)]` — CP-SAT BoolVars
- `.relaxables: Dict[str, Relaxable]` — key → provenance record
- `.assumption: Dict[str, BoolVar]`
- `.solve(assume=None, time_limit, workers, log) -> (status_name, solver, core_keys)`
- `.stats() -> Dict[str, int]`

`Relaxable(key, family, description, class_id, student_id, course_id, room_id)` carries
the provenance that makes domain-level explanations possible without any language model.

`restrict_to=[course_ids]` builds student-granularity demand relaxables for those
courses only and course-granularity elsewhere. **This is the mechanism the two-level
strategy is built on and it already exists.**

### `infeasibility.py` (104 lines) — controlled induction

- `capacity_tighten(inst, beta) -> InductionResult` — scales every room capacity and
  class limit by β, floor, never below 1
- `demand_broaden(inst, extra_per_student, seed) -> InductionResult` — adds course
  requests drawn from courses the student does not already take
- `find_threshold(inst, is_infeasible, lo, hi, tol, induce) -> (threshold, trace)` —
  binary search for the **largest** parameter still yielding infeasibility, because an
  instance made infeasible by drastic scaling has many overlapping causes and its
  conflicts say little

### `mus.py` (177 lines) — diagnosis

- `Diagnoser(jm, call_time_limit, budget_seconds, workers)`
- `.diagnose(method="deletion"|"quickxplain") -> DiagnosisResult`
- `.explain(keys) -> List[str]` — domain-level rendering
- `.by_family(keys) -> Dict[str, int]`
- `DiagnosisResult(status, core, mus, solver_calls, core_seconds, minimise_seconds)`
  with `status ∈ {FEASIBLE, MUS, TIMEOUT, UNKNOWN}`

Deletion filtering is O(|core|) solver calls. QuickXplain is the divide-and-conquer
alternative with the preference order taken from the core order.

### `generate.py` (134 lines) — synthetic instances

`GenConfig(...)`, `generate(cfg) -> Element`, `write(root, path)`. Emits the same XML
dialect the parser reads, so the round trip is exercised. Synthetic instances are
development and scaling aids, never paper findings.

### Measured findings carried by this code (2 vCPU, CP-SAT 9.15, 2 workers, synthetic)

| Students | Relaxables | Granularity | Method | Status | MUS | Calls | Seconds |
|---|---|---|---|---|---|---|---|
| 40 | 144 | student | deletion | MUS | 29 | 145 | 1.5 |
| 40 | 144 | student | quickxplain | MUS | 29 | 141 | 2.9 |
| 40 | 30 | course | deletion | MUS | 3 | 31 | 0.3 |
| 100 | 440 | student | deletion | MUS | 53 | 441 | 14.6 |
| 100 | 50 | course | deletion | MUS | 3 | 51 | 1.7 |
| 300 | 1290 | student | deletion | **TIMEOUT** | — | 761 | 420.4 |
| 300 | 105 | course | deletion | MUS | 4 | 106 | 56.2 |
| 300 | 196 | two-level L2 | deletion | MUS | 91 | 197 | 186.5 |

These are development findings, not final paper results. They are the baseline that
regression tests must protect.

---

## 2. What the API needs that the solver does not yet expose

| Need | Status |
|---|---|
| Parse from an uploaded byte stream | **missing** — `parse_xml` takes a filesystem path only |
| Extract the assignment (which class at which time, in which room, with which students) | **missing** — `solve()` returns the raw `CpSolver`, no accessor |
| Efficiency objective `Z_eff(Γ)` for a given repair | **partial** — the objective is built, but there is no per-component breakdown |
| Two-level diagnosis as a callable strategy | **missing as a library function** — it exists only as the experiment script `run_twolevel.py` |
| Minimal correction sets | **missing entirely** — no `mcs.py` |
| Minimality verification of a candidate | **missing** |
| Per-student incidence `γ_s(Γ)` | **missing** |
| OWA aggregation, λ objective, PoER | **missing** |
| Progress reporting during a long run | **missing** — no callback hook |

---

## 3. What must be wrapped (used as-is, behind a service)

- `parse_xml` / `validate_parse` → `instance_adapter.py`
- `JointModel` construction and `.solve()` → `solver_service.py`
- `capacity_tighten` / `demand_broaden` / `find_threshold` → `solver_service.py`
- `Diagnoser.diagnose` / `.explain` / `.by_family` → `diagnosis_service.py`
- `Relaxable` provenance → `result_mapper.py`

No OR-Tools model construction goes into a FastAPI route handler. Routes call services;
services call the solver package.

---

## 4. What must be extended (added to the solver package, nothing rewritten)

New modules, all additive:

| File | Adds |
|---|---|
| `solver/equitab_solver/solution.py` | assignment extraction and `Z_eff` with per-component breakdown |
| `solver/equitab_solver/mcs.py` | implicit hitting sets, minimality verification |
| `solver/equitab_solver/incidence.py` | attribution rules, `γ_s(Γ)`, constants as explicit parameters |
| `solver/equitab_solver/equity.py` | OWA, λ objective, PoER, Gini as a secondary statistic |
| `solver/equitab_solver/strategies.py` | two-level diagnosis with per-level timings |

Two small additive changes to existing files:

1. `instance.py` — add `parse_string(xml_text) -> Instance`. `parse_xml` is refactored to
   call it, so the existing path-based behaviour is unchanged and remains tested.
2. `mus.py` — add an optional `progress` callback to `Diagnoser`. Default `None`, so
   existing behaviour and call sites are untouched.

---

## 5. What must NOT be changed

- **The mathematical formulation.** Constraint set, linearisation, variable domains,
  the restriction of `z` to `C_s`, and the generation of clash constraints over `P` only.
- **`hard_clash=True` as the default.** ITC-2019 makes the student clash soft and
  penalised; EQUITAB makes it hard. That divergence is what makes an over-subscribed
  instance genuinely infeasible and so gives diagnosis something to work on. It is a
  stated assumption of the paper, not a bug.
- **`find_threshold` searching for the largest infeasible parameter**, not the smallest.
- **Deletion filtering semantics.** `verdict is None` (solver undetermined) keeps the
  constraint, which is the safe direction. Do not "optimise" that to a drop.
- **The four relaxable families and their keys.** The key format
  (`family::...`) is what `restrict_to` and provenance mapping depend on.
- **`validate_parse` returning warnings rather than raising.** A tolerant parser plus a
  loud validator is deliberate: it surfaces a schema mismatch as a named problem rather
  than a stack trace or, worse, a silent misread.
- **The measured findings above.** If a change makes a number move, that is a result to
  report, not a number to overwrite.

---

## 6. Non-duplication rule

The solver package is the single source of truth for optimisation logic. The backend
stores, schedules, maps and serves; it does not re-implement a model, a conflict
procedure, or an aggregation. If the backend appears to need optimisation logic, the
logic belongs in the solver package and the backend calls it.
