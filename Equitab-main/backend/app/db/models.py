"""Persistence model.

The schema mirrors the research domain rather than a generic CRUD app:

  Instance          an uploaded or generated timetabling instance
  InstanceVariant   an instance after controlled infeasibility induction
  SolverRun         one execution of a pipeline stage against a variant
  Conflict          a minimal unsatisfiable subset produced by diagnosis
  ConflictMember    one relaxable constraint inside a conflict, with provenance
  RepairCandidate   a minimal correction set
  RepairMember      one relaxable constraint inside a repair
  IncidenceRecord   per-student repair burden under one repair candidate
  EquityEvaluation  an OWA evaluation of one repair at one lambda

No solver values are written by the API layer. Rows appear only when a worker
has actually computed them.
"""

from __future__ import annotations

import enum
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


# ---------------------------------------------------------------------------
# enums
# ---------------------------------------------------------------------------

class InstanceSource(str, enum.Enum):
    UPLOAD = "upload"
    SYNTHETIC = "synthetic"
    BENCHMARK = "benchmark"


class InductionMethod(str, enum.Enum):
    NONE = "none"
    CAPACITY_TIGHTEN = "capacity_tighten"
    DEMAND_BROADEN = "demand_broaden"


class RunStage(str, enum.Enum):
    PARSE = "parse"
    SOLVE = "solve"
    DIAGNOSE = "diagnose"
    REPAIR = "repair"
    EQUITY = "equity"


class RunStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class FeasibilityStatus(str, enum.Enum):
    UNKNOWN = "unknown"
    FEASIBLE = "feasible"
    INFEASIBLE = "infeasible"


class ConstraintFamily(str, enum.Enum):
    CLASS_LIMIT = "class_limit"
    ROOM_CAPACITY = "room_capacity"
    AVAILABILITY = "availability"
    COURSE_DEMAND = "course_demand"


class Granularity(str, enum.Enum):
    STUDENT = "student"
    COURSE = "course"
    TWO_LEVEL = "two_level"


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

class Instance(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "instances"

    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    source: Mapped[InstanceSource] = mapped_column(
        Enum(InstanceSource, native_enum=False), nullable=False
    )
    description: Mapped[Optional[str]] = mapped_column(Text)

    # verbatim instance file, so a run is always reproducible from the row
    raw_xml: Mapped[Optional[str]] = mapped_column(Text)

    # cardinalities, filled by the parse stage only
    n_students: Mapped[Optional[int]] = mapped_column(Integer)
    n_courses: Mapped[Optional[int]] = mapped_column(Integer)
    n_classes: Mapped[Optional[int]] = mapped_column(Integer)
    n_rooms: Mapped[Optional[int]] = mapped_column(Integer)
    n_distributions: Mapped[Optional[int]] = mapped_column(Integer)
    n_conflict_pairs: Mapped[Optional[int]] = mapped_column(Integer)
    n_student_class_vars: Mapped[Optional[int]] = mapped_column(Integer)

    # output of validate_parse(); empty list means the schema assumptions held
    parse_warnings: Mapped[Optional[list]] = mapped_column(JSON)
    generator_config: Mapped[Optional[dict]] = mapped_column(JSON)

    variants: Mapped[List["InstanceVariant"]] = relationship(
        back_populates="instance", cascade="all, delete-orphan"
    )


class InstanceVariant(UUIDMixin, TimestampMixin, Base):
    """An instance after controlled infeasibility induction.

    The benchmark instances are feasible by construction, so infeasible
    instances must be produced deliberately and reproducibly.
    """

    __tablename__ = "instance_variants"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    induction_method: Mapped[InductionMethod] = mapped_column(
        Enum(InductionMethod, native_enum=False), nullable=False
    )
    induction_parameter: Mapped[Optional[float]] = mapped_column(Float)
    seed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    feasibility: Mapped[FeasibilityStatus] = mapped_column(
        Enum(FeasibilityStatus, native_enum=False),
        default=FeasibilityStatus.UNKNOWN,
        nullable=False,
    )

    instance: Mapped[Instance] = relationship(back_populates="variants")
    runs: Mapped[List["SolverRun"]] = relationship(
        back_populates="variant", cascade="all, delete-orphan"
    )


class SolverRun(UUIDMixin, TimestampMixin, Base):
    """One execution of a pipeline stage.

    Everything needed to reproduce the run is recorded on the row: solver
    identity and version, thread count, time limit and seed.
    """

    __tablename__ = "solver_runs"

    variant_id: Mapped[str] = mapped_column(
        ForeignKey("instance_variants.id", ondelete="CASCADE"), index=True
    )
    stage: Mapped[RunStage] = mapped_column(
        Enum(RunStage, native_enum=False), nullable=False
    )
    status: Mapped[RunStatus] = mapped_column(
        Enum(RunStatus, native_enum=False), default=RunStatus.QUEUED, nullable=False
    )
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(80), index=True)

    granularity: Mapped[Optional[Granularity]] = mapped_column(
        Enum(Granularity, native_enum=False)
    )
    method: Mapped[Optional[str]] = mapped_column(String(40))

    solver_name: Mapped[Optional[str]] = mapped_column(String(60))
    solver_version: Mapped[Optional[str]] = mapped_column(String(40))
    workers: Mapped[Optional[int]] = mapped_column(Integer)
    time_limit_seconds: Mapped[Optional[float]] = mapped_column(Float)
    seed: Mapped[Optional[int]] = mapped_column(Integer)

    # measured outcomes; null until the worker fills them
    wall_seconds: Mapped[Optional[float]] = mapped_column(Float)
    solver_calls: Mapped[Optional[int]] = mapped_column(Integer)
    objective_value: Mapped[Optional[float]] = mapped_column(Float)
    optimality_gap: Mapped[Optional[float]] = mapped_column(Float)
    model_variables: Mapped[Optional[int]] = mapped_column(Integer)
    model_constraints: Mapped[Optional[int]] = mapped_column(Integer)
    n_relaxables: Mapped[Optional[int]] = mapped_column(Integer)

    # progress, persisted so the UI can poll rather than hold a socket open
    progress_stage: Mapped[Optional[str]] = mapped_column(String(60))
    progress_percent: Mapped[Optional[int]] = mapped_column(Integer)
    progress_detail: Mapped[Optional[dict]] = mapped_column(JSON)

    # two-level diagnosis is measured per stage, not just in total
    level_1_seconds: Mapped[Optional[float]] = mapped_column(Float)
    level_2_seconds: Mapped[Optional[float]] = mapped_column(Float)
    level_1_mus_size: Mapped[Optional[int]] = mapped_column(Integer)
    level_2_mus_size: Mapped[Optional[int]] = mapped_column(Integer)
    implicated_courses: Mapped[Optional[list]] = mapped_column(JSON)

    # repair generation: whether the search finished or ran out of budget
    exhaustive: Mapped[Optional[bool]] = mapped_column(Boolean)
    stop_reason: Mapped[Optional[str]] = mapped_column(String(80))

    error_message: Mapped[Optional[str]] = mapped_column(Text)
    extra: Mapped[Optional[dict]] = mapped_column(JSON)

    variant: Mapped[InstanceVariant] = relationship(back_populates="runs")
    conflicts: Mapped[List["Conflict"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    repairs: Mapped[List["RepairCandidate"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_runs_variant_stage", "variant_id", "stage"),)


class Conflict(UUIDMixin, TimestampMixin, Base):
    """A minimal unsatisfiable subset.

    Minimal with respect to set inclusion, not cardinality. `core_size` records
    the raw solver core it was minimised from, which is informative because the
    reduction achieved by the solver alone has been observed to be nil.
    """

    __tablename__ = "conflicts"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("solver_runs.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    core_size: Mapped[Optional[int]] = mapped_column(Integer)
    mus_size: Mapped[int] = mapped_column(Integer, nullable=False)
    minimised: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    level: Mapped[Optional[int]] = mapped_column(Integer)
    granularity: Mapped[Optional[Granularity]] = mapped_column(
        Enum(Granularity, native_enum=False)
    )

    run: Mapped[SolverRun] = relationship(back_populates="conflicts")
    members: Mapped[List["ConflictMember"]] = relationship(
        back_populates="conflict", cascade="all, delete-orphan"
    )


class ConflictMember(UUIDMixin, Base):
    """One relaxable constraint inside a conflict, with its provenance.

    `description` is the domain-level rendering; the id columns are what make
    aggregation and attribution possible.
    """

    __tablename__ = "conflict_members"

    conflict_id: Mapped[str] = mapped_column(
        ForeignKey("conflicts.id", ondelete="CASCADE"), index=True
    )
    relaxable_key: Mapped[str] = mapped_column(String(300), nullable=False)
    family: Mapped[ConstraintFamily] = mapped_column(
        Enum(ConstraintFamily, native_enum=False), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)

    class_ref: Mapped[Optional[str]] = mapped_column(String(120))
    course_ref: Mapped[Optional[str]] = mapped_column(String(120))
    student_ref: Mapped[Optional[str]] = mapped_column(String(120))
    room_ref: Mapped[Optional[str]] = mapped_column(String(120))

    conflict: Mapped[Conflict] = relationship(back_populates="members")


class RepairCandidate(UUIDMixin, TimestampMixin, Base):
    """A minimal correction set.

    Every MCS is a minimal hitting set of the conflict family, so the set of
    rows here is the space of admissible minimal repairs over which the equity
    criterion operates.
    """

    __tablename__ = "repair_candidates"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("solver_runs.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cardinality: Mapped[int] = mapped_column(Integer, nullable=False)

    verified_feasible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # whether verification RAN, distinct from whether it concluded minimal
    minimality_checked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_minimal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    necessary_count: Mapped[Optional[int]] = mapped_column(Integer)
    redundant_count: Mapped[Optional[int]] = mapped_column(Integer)
    undetermined_count: Mapped[Optional[int]] = mapped_column(Integer)
    solver_seconds: Mapped[Optional[float]] = mapped_column(Float)
    affected_students: Mapped[Optional[int]] = mapped_column(Integer)
    cost_components: Mapped[Optional[dict]] = mapped_column(JSON)
    relaxation_magnitudes: Mapped[Optional[dict]] = mapped_column(JSON)

    repair_cost: Mapped[Optional[float]] = mapped_column(Float)
    total_incidence: Mapped[Optional[float]] = mapped_column(Float)
    worst_incidence: Mapped[Optional[float]] = mapped_column(Float)
    gini: Mapped[Optional[float]] = mapped_column(Float)

    run: Mapped[SolverRun] = relationship(back_populates="repairs")
    members: Mapped[List["RepairMember"]] = relationship(
        back_populates="repair", cascade="all, delete-orphan"
    )
    incidence: Mapped[List["IncidenceRecord"]] = relationship(
        back_populates="repair", cascade="all, delete-orphan"
    )
    evaluations: Mapped[List["EquityEvaluation"]] = relationship(
        back_populates="repair", cascade="all, delete-orphan"
    )


class RepairMember(UUIDMixin, Base):
    __tablename__ = "repair_members"

    repair_id: Mapped[str] = mapped_column(
        ForeignKey("repair_candidates.id", ondelete="CASCADE"), index=True
    )
    relaxable_key: Mapped[str] = mapped_column(String(300), nullable=False)
    family: Mapped[ConstraintFamily] = mapped_column(
        Enum(ConstraintFamily, native_enum=False), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    magnitude: Mapped[Optional[float]] = mapped_column(Float)

    repair: Mapped[RepairCandidate] = relationship(back_populates="members")


class IncidenceRecord(UUIDMixin, Base):
    """Per-student repair burden under one repair candidate.

    This is the quantity the framework exists to make visible. It measures the
    consequence of relaxation for a student, not the number of constraints
    violated.
    """

    __tablename__ = "incidence_records"

    repair_id: Mapped[str] = mapped_column(
        ForeignKey("repair_candidates.id", ondelete="CASCADE"), index=True
    )
    student_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    burden: Mapped[float] = mapped_column(Float, nullable=False)
    breakdown: Mapped[Optional[dict]] = mapped_column(JSON)

    repair: Mapped[RepairCandidate] = relationship(back_populates="incidence")

    __table_args__ = (
        UniqueConstraint("repair_id", "student_ref", name="uq_incidence_repair_student"),
    )


class EquityEvaluation(UUIDMixin, TimestampMixin, Base):
    """An OWA evaluation of one repair at one lambda.

    `attribution_constants` is stored because the attribution rules are stated
    assumptions, and sensitivity to them has to be reportable.
    """

    __tablename__ = "equity_evaluations"

    repair_id: Mapped[str] = mapped_column(
        ForeignKey("repair_candidates.id", ondelete="CASCADE"), index=True
    )
    lambda_value: Mapped[float] = mapped_column(Float, nullable=False)
    owa_weights_label: Mapped[str] = mapped_column(String(80), nullable=False)
    retained_levels: Mapped[Optional[list]] = mapped_column(JSON)

    owa_value: Mapped[float] = mapped_column(Float, nullable=False)
    efficiency_value: Mapped[float] = mapped_column(Float, nullable=False)
    combined_value: Mapped[float] = mapped_column(Float, nullable=False)
    price_of_equitable_repair: Mapped[Optional[float]] = mapped_column(Float)
    # machine-readable: ok | undefined_zero_baseline | not_available
    poer_status: Mapped[Optional[str]] = mapped_column(String(40))
    worst_case_incidence: Mapped[Optional[float]] = mapped_column(Float)
    total_incidence: Mapped[Optional[float]] = mapped_column(Float)
    mean_incidence: Mapped[Optional[float]] = mapped_column(Float)
    gini: Mapped[Optional[float]] = mapped_column(Float)
    tail_levels: Mapped[Optional[dict]] = mapped_column(JSON)
    attribution_constants: Mapped[Optional[dict]] = mapped_column(JSON)

    repair: Mapped[RepairCandidate] = relationship(back_populates="evaluations")


# ---------------------------------------------------------------------------
# Normalised instance contents
#
# The raw XML stays on the instance row so a run is always reproducible from
# the exact bytes. These tables make the same content queryable without
# re-parsing, and are written only by the parse stage.
# ---------------------------------------------------------------------------

class InstanceRoom(UUIDMixin, Base):
    __tablename__ = "instance_rooms"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    unavailable: Mapped[Optional[list]] = mapped_column(JSON)

    __table_args__ = (UniqueConstraint("instance_id", "ref", name="uq_room_ref"),)


class InstanceCourse(UUIDMixin, Base):
    __tablename__ = "instance_courses"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    n_configs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    n_classes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    n_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (UniqueConstraint("instance_id", "ref", name="uq_course_ref"),)


class InstanceConfig(UUIDMixin, Base):
    __tablename__ = "instance_configs"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    course_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    ref: Mapped[str] = mapped_column(String(120), nullable=False)


class InstanceSubpart(UUIDMixin, Base):
    __tablename__ = "instance_subparts"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    course_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    config_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    class_refs: Mapped[Optional[list]] = mapped_column(JSON)


class InstanceClass(UUIDMixin, Base):
    __tablename__ = "instance_classes"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    course_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    config_ref: Mapped[Optional[str]] = mapped_column(String(120))
    subpart_ref: Mapped[Optional[str]] = mapped_column(String(120))
    parent_ref: Mapped[Optional[str]] = mapped_column(String(120))
    enrolment_limit: Mapped[Optional[int]] = mapped_column(Integer)
    needs_room: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    n_time_options: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    n_room_options: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (UniqueConstraint("instance_id", "ref", name="uq_class_ref"),)


class InstanceClassTime(UUIDMixin, Base):
    """One admissible time pattern for a class."""

    __tablename__ = "instance_class_times"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    class_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    option_index: Mapped[int] = mapped_column(Integer, nullable=False)
    days: Mapped[str] = mapped_column(String(32), nullable=False)
    start: Mapped[int] = mapped_column(Integer, nullable=False)
    length: Mapped[int] = mapped_column(Integer, nullable=False)
    weeks: Mapped[str] = mapped_column(String(64), nullable=False)
    penalty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class InstanceClassRoom(UUIDMixin, Base):
    """One admissible room for a class."""

    __tablename__ = "instance_class_rooms"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    class_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    room_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    penalty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class InstanceStudent(UUIDMixin, Base):
    __tablename__ = "instance_students"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    course_refs: Mapped[Optional[list]] = mapped_column(JSON)
    n_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (UniqueConstraint("instance_id", "ref", name="uq_student_ref"),)


class InstanceDistribution(UUIDMixin, Base):
    """Distribution constraints as parsed.

    Stored for completeness; the current CP-SAT model does not yet enforce them,
    and nothing in the pipeline pretends otherwise.
    """

    __tablename__ = "instance_distributions"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(80), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    penalty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    class_refs: Mapped[Optional[list]] = mapped_column(JSON)


# ---------------------------------------------------------------------------
# Phase 3: experiments
# ---------------------------------------------------------------------------

class ExperimentStatus(str, enum.Enum):
    DRAFT = "draft"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExperimentMethod(str, enum.Enum):
    B1_WEIGHTED_ELASTIC = "b1_weighted_elastic"
    B2_SOLVER_DEFAULT = "b2_solver_default"
    B3_MIN_CARDINALITY_MCS = "b3_min_cardinality_mcs"
    B4_TWO_STAGE = "b4_two_stage"
    PROPOSED_MCS_OWA = "proposed_mcs_owa"


class RecordStatus(str, enum.Enum):
    """The outcome of one experiment cell.

    Every one of these is a result. A timeout tells us something about the
    method at that scale; an instance that stayed infeasible tells us the
    correction-set search found nothing inside its budget. None of them is a
    missing value, and none is filtered out of a table.
    """

    COMPLETED = "completed"
    FEASIBLE_NO_REPAIR_NEEDED = "feasible_no_repair_needed"
    INFEASIBLE_UNREPAIRED = "infeasible_unrepaired"
    TIMEOUT = "timeout"
    ERROR = "error"


class Experiment(UUIDMixin, TimestampMixin, Base):
    """One experiment: a configuration plus the records it produced.

    The configuration is stored verbatim in `config`, and `commit_hash` and
    `environment` record the code and machine that measured it. Without those
    three the numbers below are not reproducible and must not be quoted.
    """

    __tablename__ = "experiments"

    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[ExperimentStatus] = mapped_column(
        Enum(ExperimentStatus, native_enum=False),
        default=ExperimentStatus.DRAFT,
        nullable=False,
    )
    # the YAML/JSON configuration as supplied, never normalised away
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    ablation: Mapped[Optional[str]] = mapped_column(String(60))

    celery_task_id: Mapped[Optional[str]] = mapped_column(String(80), index=True)
    runner_experiment_id: Mapped[Optional[str]] = mapped_column(String(40), index=True)

    commit_hash: Mapped[Optional[str]] = mapped_column(String(64))
    working_tree_dirty: Mapped[Optional[bool]] = mapped_column(Boolean)
    environment: Mapped[Optional[dict]] = mapped_column(JSON)

    n_cells_planned: Mapped[Optional[int]] = mapped_column(Integer)
    n_cells_done: Mapped[Optional[int]] = mapped_column(Integer)
    progress_stage: Mapped[Optional[str]] = mapped_column(String(80))
    progress_percent: Mapped[Optional[int]] = mapped_column(Integer)

    started_at: Mapped[Optional[str]] = mapped_column(String(40))
    finished_at: Mapped[Optional[str]] = mapped_column(String(40))
    wall_seconds: Mapped[Optional[float]] = mapped_column(Float)

    # where the authoritative artefacts were written on disk
    raw_path: Mapped[Optional[str]] = mapped_column(Text)
    log_path: Mapped[Optional[str]] = mapped_column(Text)
    summary_json_path: Mapped[Optional[str]] = mapped_column(Text)
    summary_csv_path: Mapped[Optional[str]] = mapped_column(Text)

    # derived; recomputed from the records, never authored
    summary: Mapped[Optional[dict]] = mapped_column(JSON)
    error_message: Mapped[Optional[str]] = mapped_column(Text)

    records: Mapped[List["ExperimentRecordRow"]] = relationship(
        back_populates="experiment", cascade="all, delete-orphan"
    )


class ExperimentRecordRow(UUIDMixin, TimestampMixin, Base):
    """One (instance, method, granularity, lambda, repeat) observation.

    Mirrors experiments/record.py field for field. Every measured column is
    nullable and a null means NOT MEASURED. The API serialises nulls as nulls
    and the UI renders them as an explicit empty state; nothing substitutes a
    zero anywhere along that path.
    """

    __tablename__ = "experiment_records"

    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), index=True
    )
    record_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    config_name: Mapped[Optional[str]] = mapped_column(String(200))
    method: Mapped[ExperimentMethod] = mapped_column(
        Enum(ExperimentMethod, native_enum=False), nullable=False, index=True
    )
    run_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # ---- instance provenance ------------------------------------------
    instance_name: Mapped[Optional[str]] = mapped_column(String(200))
    instance_source: Mapped[Optional[str]] = mapped_column(String(40))
    # True ONLY when an actual ITC-2019 file was parsed and validated.
    instance_is_benchmark: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    instance_fingerprint: Mapped[Optional[str]] = mapped_column(String(80), index=True)
    generator_config: Mapped[Optional[dict]] = mapped_column(JSON)
    induction_method: Mapped[Optional[str]] = mapped_column(String(40))
    induction_parameter: Mapped[Optional[float]] = mapped_column(Float)
    induction_seed: Mapped[Optional[int]] = mapped_column(Integer)
    parse_warnings: Mapped[Optional[list]] = mapped_column(JSON)

    n_students: Mapped[Optional[int]] = mapped_column(Integer)
    n_courses: Mapped[Optional[int]] = mapped_column(Integer)
    n_classes: Mapped[Optional[int]] = mapped_column(Integer)
    n_rooms: Mapped[Optional[int]] = mapped_column(Integer)
    n_conflict_pairs: Mapped[Optional[int]] = mapped_column(Integer)

    # ---- configuration -------------------------------------------------
    diagnosis_granularity: Mapped[Optional[Granularity]] = mapped_column(
        Enum(Granularity, native_enum=False)
    )
    diagnosis_method: Mapped[Optional[str]] = mapped_column(String(40))
    # null for a method with no lambda in its objective; that is not zero
    lambda_value: Mapped[Optional[float]] = mapped_column(Float)
    owa_scheme: Mapped[Optional[str]] = mapped_column(String(40))
    owa_weights_label: Mapped[Optional[str]] = mapped_column(String(80))
    attribution_constants: Mapped[Optional[dict]] = mapped_column(JSON)
    elastic_weights: Mapped[Optional[dict]] = mapped_column(JSON)
    call_time_limit_seconds: Mapped[Optional[float]] = mapped_column(Float)
    budget_seconds: Mapped[Optional[float]] = mapped_column(Float)
    max_candidates: Mapped[Optional[int]] = mapped_column(Integer)
    workers: Mapped[Optional[int]] = mapped_column(Integer)
    seed: Mapped[Optional[int]] = mapped_column(Integer)

    # ---- environment ---------------------------------------------------
    solver_name: Mapped[Optional[str]] = mapped_column(String(60))
    solver_version: Mapped[Optional[str]] = mapped_column(String(40))
    commit_hash: Mapped[Optional[str]] = mapped_column(String(64))
    env: Mapped[Optional[dict]] = mapped_column(JSON)

    # ---- outcome -------------------------------------------------------
    status: Mapped[RecordStatus] = mapped_column(
        Enum(RecordStatus, native_enum=False), nullable=False, index=True
    )
    feasibility_status: Mapped[Optional[str]] = mapped_column(String(20))
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    # a budget, not an answer: see summarize.caveats
    truncated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[Optional[list]] = mapped_column(JSON)

    # ---- model scale ----------------------------------------------------
    model_variables: Mapped[Optional[int]] = mapped_column(Integer)
    model_constraints: Mapped[Optional[int]] = mapped_column(Integer)
    n_relaxables: Mapped[Optional[int]] = mapped_column(Integer)

    # ---- diagnosis ------------------------------------------------------
    diagnosis_status: Mapped[Optional[str]] = mapped_column(String(20))
    level_1_mus_size: Mapped[Optional[int]] = mapped_column(Integer)
    level_2_mus_size: Mapped[Optional[int]] = mapped_column(Integer)
    level_1_seconds: Mapped[Optional[float]] = mapped_column(Float)
    level_2_seconds: Mapped[Optional[float]] = mapped_column(Float)
    diagnosis_solver_calls: Mapped[Optional[int]] = mapped_column(Integer)
    diagnosis_seconds: Mapped[Optional[float]] = mapped_column(Float)
    implicated_courses: Mapped[Optional[list]] = mapped_column(JSON)

    # ---- repair ---------------------------------------------------------
    n_candidates: Mapped[Optional[int]] = mapped_column(Integer)
    selected_cardinality: Mapped[Optional[int]] = mapped_column(Integer)
    selected_keys: Mapped[Optional[list]] = mapped_column(JSON)
    selected_families: Mapped[Optional[dict]] = mapped_column(JSON)
    repair_verified_feasible: Mapped[Optional[bool]] = mapped_column(Boolean)
    # null means minimality was never checked: unknown, not false
    repair_verified_minimal: Mapped[Optional[bool]] = mapped_column(Boolean)
    repair_exhaustive: Mapped[Optional[bool]] = mapped_column(Boolean)
    repair_stop_reason: Mapped[Optional[str]] = mapped_column(String(80))
    repair_solver_calls: Mapped[Optional[int]] = mapped_column(Integer)
    repair_seconds: Mapped[Optional[float]] = mapped_column(Float)

    # ---- efficiency ------------------------------------------------------
    solution_status: Mapped[Optional[str]] = mapped_column(String(20))
    efficiency_value: Mapped[Optional[float]] = mapped_column(Float)
    objective_value: Mapped[Optional[float]] = mapped_column(Float)
    optimality_gap: Mapped[Optional[float]] = mapped_column(Float)
    relaxation_magnitudes: Mapped[Optional[dict]] = mapped_column(JSON)

    # ---- equity ----------------------------------------------------------
    total_incidence: Mapped[Optional[float]] = mapped_column(Float)
    worst_incidence: Mapped[Optional[float]] = mapped_column(Float)
    mean_incidence: Mapped[Optional[float]] = mapped_column(Float)
    affected_students: Mapped[Optional[int]] = mapped_column(Integer)
    gini: Mapped[Optional[float]] = mapped_column(Float)
    owa_value: Mapped[Optional[float]] = mapped_column(Float)
    combined_value: Mapped[Optional[float]] = mapped_column(Float)
    tail_levels: Mapped[Optional[dict]] = mapped_column(JSON)
    poer_value: Mapped[Optional[float]] = mapped_column(Float)
    poer_status: Mapped[Optional[str]] = mapped_column(String(40))

    # ---- induction provenance (Phase 4A.5 amendment) ----------------------
    # The induction is an experimental device creating controlled infeasibility
    # under the EQUITAB modeled constraint subset, not a property of ITC-2019.
    # Both statuses are stored so a row cannot be read as "ITC-2019 infeasible".
    induction_beta: Mapped[Optional[float]] = mapped_column(Float)
    pre_induction_status: Mapped[Optional[str]] = mapped_column(String(20))
    post_induction_status: Mapped[Optional[str]] = mapped_column(String(20))

    # ---- diagnosis strategy detail (Phase 4A.5 amendment) -----------------
    core_size: Mapped[Optional[int]] = mapped_column(Integer)
    diagnosis_level2_reached: Mapped[Optional[bool]] = mapped_column(Boolean)

    # ---- benchmark provenance (Phase 4A frozen protocol) -----------------
    # Which frozen population a row belongs to, and which official file it was
    # measured against. instance_fingerprint above is that file's sha256.
    benchmark: Mapped[Optional[str]] = mapped_column(String(40))
    benchmark_population: Mapped[Optional[str]] = mapped_column(String(40))
    instance_file: Mapped[Optional[str]] = mapped_column(String(120))
    n_distributions: Mapped[Optional[int]] = mapped_column(Integer)

    # ---- modelled scope --------------------------------------------------
    # Carried per row so no figure can be read as unrestricted ITC-2019
    # feasibility, and so equity nulls are distinguishable from zeros.
    modeled_subset: Mapped[Optional[str]] = mapped_column(Text)
    unsupported_features: Mapped[Optional[list]] = mapped_column(JSON)
    equity_applicable: Mapped[Optional[bool]] = mapped_column(Boolean)

    # ---- frozen configuration --------------------------------------------
    ablation: Mapped[Optional[str]] = mapped_column(String(40))
    overlap_encoding: Mapped[Optional[str]] = mapped_column(String(20))
    solve_time_limit_seconds: Mapped[Optional[float]] = mapped_column(Float)
    construction_time_limit_seconds: Mapped[Optional[float]] = mapped_column(Float)
    diagnosis_budget_seconds: Mapped[Optional[float]] = mapped_column(Float)
    duplicate_patience: Mapped[Optional[int]] = mapped_column(Integer)
    repeats: Mapped[Optional[int]] = mapped_column(Integer)
    pythonhashseed: Mapped[Optional[str]] = mapped_column(String(20))
    memory_limit_mb: Mapped[Optional[int]] = mapped_column(Integer)

    # ---- diagnosis verification ------------------------------------------
    mus_verified_infeasible: Mapped[Optional[bool]] = mapped_column(Boolean)
    mus_verified_subset_minimal: Mapped[Optional[bool]] = mapped_column(Boolean)

    # ---- repair enumeration ----------------------------------------------
    candidate_cardinalities: Mapped[Optional[list]] = mapped_column(JSON)
    # the frozen optimality label; a truncated enumeration can never carry an
    # optimality claim, which record.selection_basis enforces
    selection_basis: Mapped[Optional[str]] = mapped_column(String(48))

    # ---- equity detail ----------------------------------------------------
    theta_1: Mapped[Optional[float]] = mapped_column(Float)
    incidence_vector_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    incidence_vector: Mapped[Optional[list]] = mapped_column(JSON)

    # ---- scalability ------------------------------------------------------
    overlap_constraints: Mapped[Optional[int]] = mapped_column(Integer)
    arith_pair_aux_vars: Mapped[Optional[int]] = mapped_column(Integer)
    hybrid_pairwise_pairs: Mapped[Optional[int]] = mapped_column(Integer)
    hybrid_arithmetic_pairs: Mapped[Optional[int]] = mapped_column(Integer)
    hybrid_skipped_pairs: Mapped[Optional[int]] = mapped_column(Integer)
    build_seconds: Mapped[Optional[float]] = mapped_column(Float)
    peak_rss_mb: Mapped[Optional[float]] = mapped_column(Float)
    solve_seconds: Mapped[Optional[float]] = mapped_column(Float)
    timed_out: Mapped[Optional[bool]] = mapped_column(Boolean)

    # ---- timing ----------------------------------------------------------
    started_at: Mapped[Optional[str]] = mapped_column(String(40))
    finished_at: Mapped[Optional[str]] = mapped_column(String(40))
    wall_seconds: Mapped[Optional[float]] = mapped_column(Float)

    experiment: Mapped[Experiment] = relationship(back_populates="records")

    __table_args__ = (
        UniqueConstraint("experiment_id", "record_id", name="uq_experiment_record"),
        Index("ix_experiment_records_method_status", "method", "status"),
        Index("ix_experiment_records_scale", "n_students", "diagnosis_granularity"),
    )
