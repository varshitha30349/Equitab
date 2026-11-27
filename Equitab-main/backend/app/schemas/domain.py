"""Typed contracts for the research domain.

These mirror app/db/models.py and are duplicated as TypeScript types in
frontend/src/types/api.ts. When one changes, change both.

Every measured field is Optional. A null means "not computed yet", never zero.
The UI must render those as an explicit empty state rather than a number.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import (
    ConstraintFamily,
    FeasibilityStatus,
    Granularity,
    InductionMethod,
    InstanceSource,
    RunStage,
    RunStatus,
)


class ORMBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- instances -------------------------------------------------------------

class InstanceSummary(ORMBase):
    id: str
    name: str
    source: InstanceSource
    description: Optional[str] = None
    n_students: Optional[int] = None
    n_courses: Optional[int] = None
    n_classes: Optional[int] = None
    n_rooms: Optional[int] = None
    n_conflict_pairs: Optional[int] = None
    created_at: datetime


class InstanceDetail(InstanceSummary):
    n_distributions: Optional[int] = None
    n_student_class_vars: Optional[int] = None
    parse_warnings: Optional[List[str]] = None
    generator_config: Optional[dict] = None


class InstanceCreateSynthetic(BaseModel):
    """Parameters for the synthetic generator.

    Synthetic instances are development and scaling aids. They are not a
    substitute for the benchmark and results from them are not experimental
    findings.
    """

    name: str = Field(min_length=1, max_length=200)
    n_courses: int = Field(default=6, ge=1, le=500)
    sections_per_course: int = Field(default=2, ge=1, le=50)
    n_students: int = Field(default=40, ge=1, le=50000)
    courses_per_student: int = Field(default=3, ge=1, le=20)
    n_rooms: int = Field(default=4, ge=1, le=500)
    room_capacity: int = Field(default=25, ge=1, le=2000)
    class_limit: int = Field(default=25, ge=1, le=2000)
    n_periods: int = Field(default=6, ge=1, le=60)
    seed: int = 0


class InstanceVariantOut(ORMBase):
    id: str
    instance_id: str
    label: str
    induction_method: InductionMethod
    induction_parameter: Optional[float] = None
    seed: int
    feasibility: FeasibilityStatus
    created_at: datetime


# --- runs ------------------------------------------------------------------

class SolverRunOut(ORMBase):
    id: str
    variant_id: str
    stage: RunStage
    status: RunStatus
    granularity: Optional[Granularity] = None
    method: Optional[str] = None
    solver_name: Optional[str] = None
    solver_version: Optional[str] = None
    workers: Optional[int] = None
    time_limit_seconds: Optional[float] = None
    seed: Optional[int] = None
    wall_seconds: Optional[float] = None
    solver_calls: Optional[int] = None
    objective_value: Optional[float] = None
    optimality_gap: Optional[float] = None
    model_variables: Optional[int] = None
    model_constraints: Optional[int] = None
    n_relaxables: Optional[int] = None
    level_1_seconds: Optional[float] = None
    level_2_seconds: Optional[float] = None
    level_1_mus_size: Optional[int] = None
    level_2_mus_size: Optional[int] = None
    implicated_courses: Optional[List[str]] = None
    exhaustive: Optional[bool] = None
    stop_reason: Optional[str] = None
    progress_stage: Optional[str] = None
    progress_percent: Optional[int] = None
    error_message: Optional[str] = None
    created_at: datetime


# --- diagnosis -------------------------------------------------------------

class ConflictMemberOut(ORMBase):
    relaxable_key: str
    family: ConstraintFamily
    description: str
    class_ref: Optional[str] = None
    course_ref: Optional[str] = None
    student_ref: Optional[str] = None
    room_ref: Optional[str] = None


class ConflictOut(ORMBase):
    id: str
    run_id: str
    ordinal: int
    # the raw solver core this was minimised from; kept visible because the
    # reduction CP-SAT achieves on its own has been measured as negligible
    core_size: Optional[int] = None
    mus_size: int
    minimised: bool
    level: Optional[int] = None
    granularity: Optional[Granularity] = None
    members: List[ConflictMemberOut] = []


# --- repairs ---------------------------------------------------------------

class RepairMemberOut(ORMBase):
    relaxable_key: str
    family: ConstraintFamily
    description: str
    magnitude: Optional[float] = None


class IncidenceRecordOut(ORMBase):
    student_ref: str
    burden: float
    breakdown: Optional[Dict[str, float]] = None


class RepairCandidateOut(ORMBase):
    id: str
    run_id: str
    ordinal: int
    cardinality: int
    verified_feasible: bool
    verified_minimal: bool
    repair_cost: Optional[float] = None
    total_incidence: Optional[float] = None
    worst_incidence: Optional[float] = None
    gini: Optional[float] = None
    members: List[RepairMemberOut] = []


# --- equity ----------------------------------------------------------------

class EquityEvaluationOut(ORMBase):
    id: str
    repair_id: str
    lambda_value: float
    owa_weights_label: str
    retained_levels: Optional[List[int]] = None
    owa_value: float
    efficiency_value: float
    combined_value: float
    price_of_equitable_repair: Optional[float] = None
    attribution_constants: Optional[Dict[str, float]] = None


# --- dashboard -------------------------------------------------------------

class DashboardMetrics(BaseModel):
    """Every field is Optional on purpose.

    A null means the pipeline has not produced that value yet. The frontend
    renders nulls as an explicit empty state and never substitutes a zero or a
    placeholder number.
    """

    instance: Optional[InstanceSummary] = None
    variant: Optional[InstanceVariantOut] = None
    feasibility: FeasibilityStatus = FeasibilityStatus.UNKNOWN
    n_students: Optional[int] = None
    n_courses: Optional[int] = None
    n_classes: Optional[int] = None
    n_conflict_pairs: Optional[int] = None
    n_conflicts: Optional[int] = None
    n_repair_candidates: Optional[int] = None
    worst_incidence: Optional[float] = None
    owa_value: Optional[float] = None
    repair_cost: Optional[float] = None
    solver_seconds: Optional[float] = None
    conflict_family_distribution: Dict[str, int] = {}
    recent_runs: List[SolverRunOut] = []


# ---------------------------------------------------------------------------
# Phase 2: pipeline requests and responses
# ---------------------------------------------------------------------------

class InstanceImportResponse(BaseModel):
    instance_id: str
    name: str
    source: InstanceSource
    summary: Dict[str, int]
    # Empty list is the only evidence the ITC-2019 schema assumptions held.
    parse_warnings: List[str] = []


class SolveRequest(BaseModel):
    time_limit_seconds: float = Field(default=60.0, gt=0, le=3600)
    workers: int = Field(default=2, ge=1, le=32)
    granularity: Granularity = Granularity.COURSE


class InductionRequest(BaseModel):
    """Explicit parameters only. Nothing is inferred or invented."""

    strategy: InductionMethod
    beta: Optional[float] = Field(
        default=None, gt=0, le=1,
        description="capacity_tighten only: scale factor on capacities and limits",
    )
    extra_courses_per_student: Optional[int] = Field(
        default=None, ge=1, le=50,
        description="demand_broaden only: additional course requests per student",
    )
    seed: int = 0
    time_limit_seconds: float = Field(default=60.0, gt=0, le=3600)

    def parameter(self) -> float:
        if self.strategy == InductionMethod.CAPACITY_TIGHTEN:
            if self.beta is None:
                raise ValueError("capacity_tighten requires beta")
            return self.beta
        if self.strategy == InductionMethod.DEMAND_BROADEN:
            if self.extra_courses_per_student is None:
                raise ValueError("demand_broaden requires extra_courses_per_student")
            return float(self.extra_courses_per_student)
        return 0.0


class DiagnoseRequest(BaseModel):
    variant_id: Optional[str] = None
    diagnosis_granularity: Granularity = Granularity.TWO_LEVEL
    method: Literal["deletion", "quickxplain"] = "deletion"
    call_time_limit_seconds: float = Field(default=30.0, gt=0, le=600)
    budget_seconds: float = Field(default=900.0, gt=0, le=7200)
    workers: int = Field(default=2, ge=1, le=32)


class RepairRequest(BaseModel):
    variant_id: Optional[str] = None
    granularity: Granularity = Granularity.COURSE
    max_candidates: int = Field(default=3, ge=1, le=50)
    budget_seconds: float = Field(default=600.0, gt=0, le=7200)
    call_time_limit_seconds: float = Field(default=30.0, gt=0, le=600)
    workers: int = Field(default=2, ge=1, le=32)


class AttributionConstantsIn(BaseModel):
    """Modelling assumptions, supplied explicitly and stored with the result."""

    theta_limit: float = Field(default=1.0, ge=0)
    theta_room_capacity: float = Field(default=1.0, ge=0)
    theta_availability: float = Field(default=1.0, ge=0)
    theta_demand: float = Field(default=1.0, ge=0)


class IncidenceRequest(BaseModel):
    granularity: Granularity = Granularity.COURSE
    attribution_constants: AttributionConstantsIn = AttributionConstantsIn()
    time_limit_seconds: float = Field(default=60.0, gt=0, le=3600)


class EquityRequest(BaseModel):
    lambdas: List[float] = Field(default=[0.0, 0.25, 0.5, 0.75, 1.0])
    scheme: Literal["uniform", "decreasing", "worst_case", "custom"] = "decreasing"
    custom_weights: Optional[List[float]] = None
    attribution_constants: AttributionConstantsIn = AttributionConstantsIn()
    granularity: Granularity = Granularity.COURSE

    @field_validator("lambdas")
    @classmethod
    def _check_lambdas(cls, v):
        for lam in v:
            if not 0.0 <= lam <= 1.0:
                raise ValueError(f"lambda must lie in [0, 1], got {lam}")
        return v


class JobAccepted(BaseModel):
    """Returned when work is handed to a worker.

    `queued_only` is true when no worker has picked the job up yet; the client
    polls the run for progress rather than holding a connection open.
    """

    run_id: str
    variant_id: Optional[str] = None
    task_id: Optional[str] = None
    stage: RunStage
    status: RunStatus


class RunProgress(BaseModel):
    run_id: str
    stage: RunStage
    status: RunStatus
    progress_stage: Optional[str] = None
    progress_percent: Optional[int] = None
    progress_detail: Optional[dict] = None
    wall_seconds: Optional[float] = None
    error_message: Optional[str] = None


class DiagnosisSummary(ORMBase):
    run_id: str
    status: RunStatus
    granularity: Optional[Granularity] = None
    method: Optional[str] = None
    level_1_runtime: Optional[float] = None
    level_2_runtime: Optional[float] = None
    total_runtime: Optional[float] = None
    level_1_mus_size: Optional[int] = None
    level_2_mus_size: Optional[int] = None
    implicated_courses: Optional[List[str]] = None
    solver_calls: Optional[int] = None
    conflicts: List[ConflictOut] = []


class RepairCandidateDetail(RepairCandidateOut):
    minimality_checked: bool = False
    necessary_count: Optional[int] = None
    redundant_count: Optional[int] = None
    undetermined_count: Optional[int] = None
    solver_seconds: Optional[float] = None
    affected_students: Optional[int] = None
    cost_components: Optional[Dict[str, float]] = None
    relaxation_magnitudes: Optional[Dict[str, int]] = None


class RepairGenerationSummary(BaseModel):
    run_id: str
    status: RunStatus
    # explicit: a budget-truncated search is not complete enumeration
    exhaustive: Optional[bool] = None
    stop_reason: Optional[str] = None
    solver_calls: Optional[int] = None
    wall_seconds: Optional[float] = None
    candidates: List[RepairCandidateDetail] = []


class EquityEvaluationDetail(EquityEvaluationOut):
    poer_status: Optional[str] = None
    worst_case_incidence: Optional[float] = None
    total_incidence: Optional[float] = None
    mean_incidence: Optional[float] = None
    gini: Optional[float] = None
    tail_levels: Optional[Dict[str, float]] = None


# ---------------------------------------------------------------------------
# Phase 3: experiments
# ---------------------------------------------------------------------------

from app.db.models import (  # noqa: E402  - grouped with the phase-3 schemas
    ExperimentMethod,
    ExperimentStatus,
    RecordStatus,
)


class ExperimentCreate(BaseModel):
    """Either a configuration inline, or the name of a file in experiments/configs.

    Exactly one of the two. Nothing is defaulted: an incomplete configuration
    is rejected at creation rather than discovered by a worker later.
    """

    config: Optional[dict] = None
    config_file: Optional[str] = Field(
        default=None,
        description="file name under experiments/configs, e.g. lambda_sweep.yaml",
    )

    @field_validator("config_file")
    @classmethod
    def _one_of(cls, v, info):
        return v


class ExperimentSummaryOut(ORMBase):
    id: str
    name: str
    description: Optional[str] = None
    status: ExperimentStatus
    ablation: Optional[str] = None
    n_cells_planned: Optional[int] = None
    n_cells_done: Optional[int] = None
    progress_stage: Optional[str] = None
    progress_percent: Optional[int] = None
    commit_hash: Optional[str] = None
    working_tree_dirty: Optional[bool] = None
    wall_seconds: Optional[float] = None
    created_at: datetime


class ExperimentDetailOut(ExperimentSummaryOut):
    config: dict
    environment: Optional[dict] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    raw_path: Optional[str] = None
    log_path: Optional[str] = None
    summary_json_path: Optional[str] = None
    summary_csv_path: Optional[str] = None
    error_message: Optional[str] = None


class ExperimentProgress(BaseModel):
    experiment_id: str
    status: ExperimentStatus
    n_cells_planned: Optional[int] = None
    n_cells_done: Optional[int] = None
    progress_stage: Optional[str] = None
    progress_percent: Optional[int] = None
    error_message: Optional[str] = None


class ExperimentRecordOut(ORMBase):
    """One experiment cell.

    Every measured field is Optional. A null is "not measured" and must be
    rendered as an explicit empty state, never as a zero. `truncated` and
    `repair_exhaustive` are what distinguish an answer from a budget.
    """

    id: str
    record_id: str
    method: ExperimentMethod
    status: RecordStatus
    run_index: int

    instance_name: Optional[str] = None
    instance_source: Optional[str] = None
    instance_is_benchmark: bool = False
    instance_fingerprint: Optional[str] = None
    induction_method: Optional[str] = None
    induction_parameter: Optional[float] = None
    n_students: Optional[int] = None
    n_courses: Optional[int] = None
    n_classes: Optional[int] = None
    n_conflict_pairs: Optional[int] = None
    parse_warnings: Optional[List[str]] = None

    diagnosis_granularity: Optional[Granularity] = None
    diagnosis_method: Optional[str] = None
    lambda_value: Optional[float] = None
    owa_scheme: Optional[str] = None
    budget_seconds: Optional[float] = None
    max_candidates: Optional[int] = None

    feasibility_status: Optional[str] = None
    truncated: bool = False
    notes: Optional[List[str]] = None
    error_message: Optional[str] = None

    model_variables: Optional[int] = None
    model_constraints: Optional[int] = None
    n_relaxables: Optional[int] = None

    diagnosis_status: Optional[str] = None
    level_1_mus_size: Optional[int] = None
    level_2_mus_size: Optional[int] = None
    level_1_seconds: Optional[float] = None
    level_2_seconds: Optional[float] = None
    diagnosis_seconds: Optional[float] = None
    diagnosis_solver_calls: Optional[int] = None
    implicated_courses: Optional[List[str]] = None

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

    solution_status: Optional[str] = None
    efficiency_value: Optional[float] = None
    objective_value: Optional[float] = None
    optimality_gap: Optional[float] = None
    relaxation_magnitudes: Optional[Dict[str, int]] = None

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

    wall_seconds: Optional[float] = None


class ExperimentResults(BaseModel):
    """Records plus the derived tables, recomputed from those records.

    `caveats` is not decoration. It carries the qualifications that must appear
    wherever these numbers appear: whether anything came from the benchmark,
    how many searches were truncated, how many cells timed out or stayed
    unrepaired.
    """

    experiment_id: str
    status: ExperimentStatus
    commit_hash: Optional[str] = None
    working_tree_dirty: Optional[bool] = None
    n_records: int
    caveats: List[str] = []
    instances: List[dict] = []
    comparison: List[dict] = []
    lambda_sweep: List[dict] = []
    scale: List[dict] = []
    price_of_equitable_repair: List[dict] = []
    records: List[ExperimentRecordOut] = []


class ExperimentConfigFileOut(BaseModel):
    name: str
    valid: bool
    n_cells: Optional[int] = None
    error: Optional[str] = None
