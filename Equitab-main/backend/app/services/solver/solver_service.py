"""
Baseline solving, infeasibility induction and run bookkeeping.

Every run records what it would take to reproduce it: solver identity and
version, worker count, time limit and seed.

TWO RULES THAT ARE NOT NEGOTIABLE
  - TIMEOUT is never recorded as FAILED. They mean different things.
  - INFEASIBLE is never raised as an exception. It is the normal, informative
    outcome this whole project is built around.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import models
from app.services.solver import SOLVER_ROOT  # noqa: F401 - sets sys.path

import ortools  # noqa: E402
from equitab_solver import solution as sol  # noqa: E402
from equitab_solver.infeasibility import (  # noqa: E402
    capacity_tighten,
    demand_broaden,
)
from equitab_solver.instance import Instance as SolverInstance  # noqa: E402
from equitab_solver.model import JointModel  # noqa: E402

SOLVER_NAME = "ortools-cpsat"
SOLVER_VERSION = ortools.__version__


# ---------------------------------------------------------------------------
# run lifecycle
# ---------------------------------------------------------------------------

def create_run(
    db: Session,
    variant_id: str,
    stage: models.RunStage,
    *,
    granularity: Optional[models.Granularity] = None,
    method: Optional[str] = None,
    time_limit: Optional[float] = None,
    workers: Optional[int] = None,
    seed: Optional[int] = None,
    extra: Optional[dict] = None,
) -> models.SolverRun:
    run = models.SolverRun(
        variant_id=variant_id,
        stage=stage,
        status=models.RunStatus.QUEUED,
        granularity=granularity,
        method=method,
        solver_name=SOLVER_NAME,
        solver_version=SOLVER_VERSION,
        workers=workers if workers is not None else settings.SOLVER_WORKERS,
        time_limit_seconds=(
            time_limit if time_limit is not None else settings.SOLVER_TIME_LIMIT_SECONDS
        ),
        seed=seed if seed is not None else 0,
        progress_stage="queued",
        progress_percent=0,
        extra=extra,
    )
    db.add(run)
    db.flush()
    return run


def set_progress(
    db: Session,
    run: models.SolverRun,
    stage: str,
    percent: int,
    detail: Optional[Dict[str, Any]] = None,
) -> None:
    """Persist progress so the UI can poll. No socket is held open."""
    run.progress_stage = stage
    run.progress_percent = max(0, min(100, percent))
    if detail is not None:
        run.progress_detail = detail
    if run.status == models.RunStatus.QUEUED:
        run.status = models.RunStatus.RUNNING
    db.add(run)
    db.commit()


def finish_run(
    db: Session,
    run: models.SolverRun,
    status: models.RunStatus,
    *,
    wall_seconds: Optional[float] = None,
    error: Optional[str] = None,
    **fields: Any,
) -> models.SolverRun:
    run.status = status
    if wall_seconds is not None:
        run.wall_seconds = wall_seconds
    if error:
        run.error_message = error[:4000]
    for key, value in fields.items():
        if value is not None and hasattr(run, key):
            setattr(run, key, value)
    run.progress_stage = status.value
    run.progress_percent = 100 if status != models.RunStatus.FAILED else run.progress_percent
    db.add(run)
    db.commit()
    return run


# ---------------------------------------------------------------------------
# baseline solve
# ---------------------------------------------------------------------------

@dataclass
class SolveOutcome:
    status: models.RunStatus
    feasibility: models.FeasibilityStatus
    evaluation: Optional[sol.SolutionEvaluation]
    wall_seconds: float
    model_variables: int
    model_constraints: int
    n_relaxables: int


def solve_baseline(
    inst: SolverInstance,
    *,
    granularity: str = "course",
    time_limit: float = 60.0,
    workers: int = 2,
) -> SolveOutcome:
    """Solve the joint model with every constraint asserted."""
    started = time.time()
    jm = JointModel(inst, demand_granularity=granularity)
    stats = jm.stats()
    evaluation, _core = sol.solve_and_evaluate(
        jm, relaxed_keys=[], time_limit=time_limit, workers=workers
    )
    elapsed = time.time() - started

    raw = evaluation.status
    if raw in ("OPTIMAL", "FEASIBLE"):
        status = models.RunStatus.SUCCEEDED
        feasibility = models.FeasibilityStatus.FEASIBLE
    elif raw == "INFEASIBLE":
        # A normal outcome, not an error. The pipeline exists for this case.
        status = models.RunStatus.SUCCEEDED
        feasibility = models.FeasibilityStatus.INFEASIBLE
    elif raw == "UNKNOWN":
        # The solver ran out of time without deciding. Distinct from failure.
        status = models.RunStatus.TIMEOUT
        feasibility = models.FeasibilityStatus.UNKNOWN
    else:
        status = models.RunStatus.FAILED
        feasibility = models.FeasibilityStatus.UNKNOWN

    return SolveOutcome(
        status=status,
        feasibility=feasibility,
        evaluation=evaluation,
        wall_seconds=elapsed,
        model_variables=stats["variables"],
        model_constraints=stats["constraints"],
        n_relaxables=stats["relaxables"],
    )


# ---------------------------------------------------------------------------
# infeasibility induction
# ---------------------------------------------------------------------------

@dataclass
class InductionOutcome:
    instance: SolverInstance
    method: models.InductionMethod
    parameter: float
    seed: int
    label: str


def induce(
    inst: SolverInstance,
    method: models.InductionMethod,
    parameter: float,
    seed: int = 0,
) -> InductionOutcome:
    """Apply a named induction with explicit parameters.

    Nothing is chosen automatically here. The caller supplies the parameter and
    it is recorded on the variant, so the variant is reproducible from its row.
    """
    if method == models.InductionMethod.CAPACITY_TIGHTEN:
        if not 0 < parameter <= 1:
            raise ValueError(f"beta must lie in (0, 1], got {parameter!r}")
        res = capacity_tighten(inst, parameter)
        label = f"capacity_tighten β={parameter:g}"
    elif method == models.InductionMethod.DEMAND_BROADEN:
        extra = int(parameter)
        if extra < 1:
            raise ValueError(f"extra courses per student must be >= 1, got {extra}")
        res = demand_broaden(inst, extra, seed=seed)
        label = f"demand_broaden +{extra} courses (seed {seed})"
    elif method == models.InductionMethod.NONE:
        return InductionOutcome(
            instance=inst,
            method=method,
            parameter=parameter,
            seed=seed,
            label="original instance",
        )
    else:
        raise ValueError(f"unknown induction method {method!r}")

    return InductionOutcome(
        instance=res.instance,
        method=method,
        parameter=parameter,
        seed=seed,
        label=label,
    )


def variant_instance(db: Session, variant: models.InstanceVariant) -> SolverInstance:
    """Rebuild a variant's solver instance from its parent XML and parameters."""
    from app.services.solver.instance_adapter import load_solver_instance

    parent = db.get(models.Instance, variant.instance_id)
    if parent is None:
        raise ValueError(f"instance {variant.instance_id} not found")
    base = load_solver_instance(parent)
    if variant.induction_method == models.InductionMethod.NONE:
        return base
    return induce(
        base,
        variant.induction_method,
        variant.induction_parameter or 0.0,
        variant.seed,
    ).instance
