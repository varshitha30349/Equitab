"""
The experiment record: one row of the experimental results.

DESIGN RULE
-----------
Every *measured* field is Optional and defaults to None. `None` means "not
measured", and it is never rendered, exported or aggregated as zero. A method
that does not produce a diagnosis leaves the diagnosis fields None rather than
filling them with 0, because 0 is a measurement and None is its absence.

Three fields exist purely to stop results being overstated:

  instance_is_benchmark  only true when an actual ITC-2019 file was parsed and
                         validated. Synthetic instances are never labelled as
                         the benchmark.
  truncated              true when any search stopped on a time or candidate
                         budget. A truncated search yields the smallest
                         *observed* correction set, not the minimum.
  notes                  free-text qualifications that travel with the record,
                         so a caveat cannot be lost between the run and the
                         table.

A timeout is a result. An infeasible-and-unrepaired case is a result. Both are
recorded with status set accordingly and their measured fields left as far as
they got.
"""

from __future__ import annotations

import json
import platform
import sys
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


# --- method identifiers ----------------------------------------------------
# These strings are the stable keys used in configs, exports and the UI.

METHOD_B1 = "b1_weighted_elastic"
METHOD_B2 = "b2_solver_default"
METHOD_B3 = "b3_min_cardinality_mcs"
METHOD_B4 = "b4_two_stage"
METHOD_PROPOSED = "proposed_mcs_owa"

ALL_METHODS = (METHOD_B1, METHOD_B2, METHOD_B3, METHOD_B4, METHOD_PROPOSED)

METHOD_LABEL = {
    METHOD_B1: "B1 weighted elastic repair",
    METHOD_B2: "B2 solver-default relaxation",
    METHOD_B3: "B3 minimum-cardinality MCS",
    METHOD_B4: "B4 two-stage timetabling then sectioning",
    METHOD_PROPOSED: "EQUITAB MCS + OWA",
}

# --- outcome statuses ------------------------------------------------------

# --- how a selected repair may legitimately be described ------------------
# Frozen in Phase 4A. The point of the vocabulary is that NOTHING in the
# pipeline can describe a selection as optimal when the enumeration that
# produced it was truncated; `selection_basis` below derives the label from the
# enumeration outcome rather than taking a caller's word for it.
SELECTION_PROVEN_MINIMUM = "proven_minimum_cardinality"
SELECTION_BEST_OF_EXHAUSTIVE = "best_of_exhaustive_enumeration"
SELECTION_BEST_OF_ENUMERATED = "best_among_enumerated_candidates"
SELECTION_SINGLE_CANDIDATE = "single_candidate_no_choice_made"
SELECTION_NONE = "no_repair_selected"
SELECTION_NOT_APPLICABLE = "not_applicable"

ALL_SELECTION_BASES = (
    SELECTION_PROVEN_MINIMUM,
    SELECTION_BEST_OF_EXHAUSTIVE,
    SELECTION_BEST_OF_ENUMERATED,
    SELECTION_SINGLE_CANDIDATE,
    SELECTION_NONE,
    SELECTION_NOT_APPLICABLE,
)


def selection_basis(
    n_candidates=None, exhaustive=None, truncated=False, selected=False
):
    """What may honestly be claimed about a selected repair.

    `exhaustive` is the enumerator's own statement that the candidate space was
    closed. Anything less than an explicit True, or any truncation anywhere in
    the cell, caps the claim at 'best among enumerated candidates'. There is no
    path through this function that returns a proven-optimality label from a
    truncated enumeration.
    """
    if not selected:
        return SELECTION_NONE
    if not n_candidates:
        # A repair was chosen, but not by enumerating candidates -- B1's
        # weighted elastic objective and B2's unconstrained search both do
        # this. Enumeration-based optimality language simply does not apply to
        # them, which is different from no repair having been selected.
        return SELECTION_NOT_APPLICABLE
    if truncated or exhaustive is not True:
        if n_candidates == 1:
            return SELECTION_SINGLE_CANDIDATE
        return SELECTION_BEST_OF_ENUMERATED
    if n_candidates == 1:
        return SELECTION_SINGLE_CANDIDATE
    return SELECTION_BEST_OF_EXHAUSTIVE


STATUS_COMPLETED = "completed"
STATUS_FEASIBLE_NO_REPAIR = "feasible_no_repair_needed"
STATUS_INFEASIBLE_UNREPAIRED = "infeasible_unrepaired"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"

ALL_STATUSES = (
    STATUS_COMPLETED,
    STATUS_FEASIBLE_NO_REPAIR,
    STATUS_INFEASIBLE_UNREPAIRED,
    STATUS_TIMEOUT,
    STATUS_ERROR,
)


def environment() -> Dict[str, Any]:
    """Capture what is needed to interpret a timing number later."""
    info: Dict[str, Any] = {
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
    }
    try:  # pragma: no cover - import guarded so a record can always be built
        import ortools

        info["ortools_version"] = getattr(ortools, "__version__", None)
    except Exception:
        info["ortools_version"] = None
    try:
        import os

        info["cpu_count"] = os.cpu_count()
    except Exception:
        info["cpu_count"] = None
    # PYTHONHASHSEED matters here: set iteration order inside the solver
    # package is not pinned, so a core or an MCS may legitimately differ
    # between processes that differ only in this value. A record without it
    # cannot be reproduced.
    try:
        import os

        info["pythonhashseed"] = os.environ.get("PYTHONHASHSEED")
    except Exception:
        info["pythonhashseed"] = None
    info["total_memory_mb"] = _total_memory_mb()
    return info


def _total_memory_mb():
    """Physical memory visible to this process, when the platform exposes it.

    Recorded because an out-of-memory outcome is only interpretable against the
    memory that was actually available.
    """
    try:
        with open("/sys/fs/cgroup/memory.max", encoding="utf-8") as fh:
            raw = fh.read().strip()
        if raw.isdigit():
            return round(int(raw) / (1024 * 1024))
    except Exception:
        pass
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1024)
    except Exception:
        pass
    return None


@dataclass
class ExperimentRecord:
    """One (method, instance, lambda) observation."""

    # ---- identity ------------------------------------------------------
    record_id: str
    experiment_id: str
    config_name: str
    method: str
    run_index: int = 0

    # ---- instance provenance -------------------------------------------
    instance_name: Optional[str] = None
    instance_source: Optional[str] = None          # synthetic | benchmark_itc2019 | upload
    instance_is_benchmark: bool = False
    instance_fingerprint: Optional[str] = None     # sha256 of the source bytes
    generator_config: Optional[Dict[str, Any]] = None
    induction_method: Optional[str] = None
    induction_parameter: Optional[float] = None
    induction_seed: Optional[int] = None
    parse_warnings: Optional[List[str]] = None

    n_students: Optional[int] = None
    n_courses: Optional[int] = None
    n_classes: Optional[int] = None
    n_rooms: Optional[int] = None
    n_conflict_pairs: Optional[int] = None

    # ---- configuration --------------------------------------------------
    diagnosis_granularity: Optional[str] = None
    diagnosis_method: Optional[str] = None
    lambda_value: Optional[float] = None
    owa_scheme: Optional[str] = None
    owa_weights_label: Optional[str] = None
    attribution_constants: Optional[Dict[str, float]] = None
    call_time_limit_seconds: Optional[float] = None
    budget_seconds: Optional[float] = None
    max_candidates: Optional[int] = None
    workers: Optional[int] = None
    seed: Optional[int] = None
    elastic_weights: Optional[Dict[str, float]] = None

    # ---- environment -----------------------------------------------------
    solver_name: str = "CP-SAT"
    solver_version: Optional[str] = None
    commit_hash: Optional[str] = None
    env: Optional[Dict[str, Any]] = None

    # ---- outcome ---------------------------------------------------------
    status: str = STATUS_ERROR
    feasibility_status: Optional[str] = None       # feasible | infeasible | unknown
    error_message: Optional[str] = None
    truncated: bool = False
    notes: List[str] = field(default_factory=list)

    # ---- model scale -----------------------------------------------------
    model_variables: Optional[int] = None
    model_constraints: Optional[int] = None
    n_relaxables: Optional[int] = None

    # ---- diagnosis metrics -----------------------------------------------
    diagnosis_status: Optional[str] = None
    level_1_mus_size: Optional[int] = None
    level_2_mus_size: Optional[int] = None
    level_1_seconds: Optional[float] = None
    level_2_seconds: Optional[float] = None
    diagnosis_solver_calls: Optional[int] = None
    diagnosis_seconds: Optional[float] = None
    implicated_courses: Optional[List[str]] = None

    # ---- repair metrics ---------------------------------------------------
    n_candidates: Optional[int] = None
    selected_cardinality: Optional[int] = None
    selected_keys: Optional[List[str]] = None
    selected_families: Optional[Dict[str, int]] = None
    repair_verified_feasible: Optional[bool] = None
    repair_verified_minimal: Optional[bool] = None
    repair_exhaustive: Optional[bool] = None
    repair_stop_reason: Optional[str] = None
    repair_solver_calls: Optional[int] = None
    repair_seconds: Optional[float] = None

    # ---- efficiency -------------------------------------------------------
    solution_status: Optional[str] = None
    efficiency_value: Optional[float] = None
    objective_value: Optional[float] = None
    optimality_gap: Optional[float] = None
    relaxation_magnitudes: Optional[Dict[str, int]] = None

    # ---- equity -----------------------------------------------------------
    total_incidence: Optional[float] = None
    worst_incidence: Optional[float] = None
    mean_incidence: Optional[float] = None
    affected_students: Optional[int] = None
    gini: Optional[float] = None
    owa_value: Optional[float] = None
    combined_value: Optional[float] = None
    tail_levels: Optional[Dict[str, float]] = None
    poer_value: Optional[float] = None
    poer_status: Optional[str] = None

    # ---- induction provenance (Phase 4A.5 amendment) ----------------------
    # The induction is an EXPERIMENTAL DEVICE that creates controlled
    # infeasibility under the EQUITAB modeled constraint subset. It is not a
    # property of the original ITC-2019 problem, and these three fields exist
    # so a row can never be read as "ITC-2019 is infeasible": the status before
    # and after the induction are both on the record, side by side.
    induction_beta: Optional[float] = None
    pre_induction_status: Optional[str] = None      # probe on the file as given
    post_induction_status: Optional[str] = None     # probe after induction

    # ---- diagnosis strategy detail (Phase 4A.5 amendment) -----------------
    # `diagnosis_granularity` names the strategy ('two_level', 'course',
    # 'student'). For two-level, level 2 is the student-refinement pass;
    # `diagnosis_level2_reached` says whether it actually ran, so a two-level
    # row that stopped after its course-granularity level 1 cannot be mistaken
    # for a completed two-level diagnosis or for a course-level control row.
    core_size: Optional[int] = None                 # RAW solver core, not a MUS
    diagnosis_level2_reached: Optional[bool] = None

    # ---- benchmark provenance (Phase 4A) ----------------------------------
    # Which frozen population this row belongs to, and which official file it
    # was measured against. `instance_fingerprint` above is that file's sha256.
    benchmark: Optional[str] = None                 # e.g. "itc2019"
    benchmark_population: Optional[str] = None      # all | student | zero_student
    instance_file: Optional[str] = None             # official filename
    n_distributions: Optional[int] = None

    # ---- modelled scope (Phase 4A) ----------------------------------------
    # Carried on every row so that no figure can be read as unrestricted
    # ITC-2019 feasibility.
    modeled_subset: Optional[str] = None
    unsupported_features: Optional[List[str]] = None
    equity_applicable: Optional[bool] = None        # False on zero-student rows

    # ---- frozen configuration (Phase 4A) ----------------------------------
    ablation: Optional[str] = None
    overlap_encoding: Optional[str] = None
    solve_time_limit_seconds: Optional[float] = None
    construction_time_limit_seconds: Optional[float] = None
    diagnosis_budget_seconds: Optional[float] = None
    duplicate_patience: Optional[int] = None
    repeats: Optional[int] = None
    pythonhashseed: Optional[str] = None
    memory_limit_mb: Optional[int] = None

    # ---- diagnosis verification (Phase 4A) --------------------------------
    mus_verified_infeasible: Optional[bool] = None
    mus_verified_subset_minimal: Optional[bool] = None

    # ---- repair enumeration (Phase 4A) ------------------------------------
    candidate_cardinalities: Optional[List[int]] = None
    selection_basis: Optional[str] = None

    # ---- equity detail (Phase 4A) -----------------------------------------
    theta_1: Optional[float] = None                 # worst-case, named as in the paper
    incidence_vector_sha256: Optional[str] = None
    incidence_vector: Optional[List[float]] = None  # opt-in; large

    # ---- scalability (Phase 4A) -------------------------------------------
    overlap_constraints: Optional[int] = None
    arith_pair_aux_vars: Optional[int] = None
    hybrid_pairwise_pairs: Optional[int] = None
    hybrid_arithmetic_pairs: Optional[int] = None
    hybrid_skipped_pairs: Optional[int] = None
    build_seconds: Optional[float] = None
    peak_rss_mb: Optional[float] = None
    solve_seconds: Optional[float] = None
    timed_out: Optional[bool] = None

    # ---- timing -----------------------------------------------------------
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    wall_seconds: Optional[float] = None

    # ------------------------------------------------------------------
    def note(self, text: str) -> None:
        """Attach a qualification that must travel with the result."""
        if text not in self.notes:
            self.notes.append(text)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), sort_keys=True, default=str)

    @classmethod
    def field_names(cls) -> List[str]:
        return [f.name for f in fields(cls)]

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExperimentRecord":
        known = set(cls.field_names())
        return cls(**{k: v for k, v in data.items() if k in known})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_jsonl(path: str, records: List[ExperimentRecord]) -> None:
    """Append records as JSON lines. Append, never truncate."""
    with open(path, "a", encoding="utf-8") as fh:
        for r in records:
            fh.write(r.to_json() + "\n")


def read_jsonl(path: str) -> List[ExperimentRecord]:
    out: List[ExperimentRecord] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(ExperimentRecord.from_dict(json.loads(line)))
    return out
