"""
Repair generation: minimal correction sets, verified before they are recorded.

A candidate is stored as minimal only when verification RAN and CONCLUDED
minimal. `minimality_checked` and `verified_minimal` are separate columns for
exactly that reason.

The run's `exhaustive` and `stop_reason` record why generation stopped. A
budget-truncated search is never described as complete enumeration.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.db import models
from app.services.solver import SOLVER_ROOT  # noqa: F401 - sets sys.path

from equitab_solver import mcs, solution as sol  # noqa: E402
from equitab_solver.model import JointModel  # noqa: E402

_FAMILY = {
    "class_limit": models.ConstraintFamily.CLASS_LIMIT,
    "room_capacity": models.ConstraintFamily.ROOM_CAPACITY,
    "availability": models.ConstraintFamily.AVAILABILITY,
    "course_demand": models.ConstraintFamily.COURSE_DEMAND,
}


@dataclass
class RepairOutcome:
    generation: mcs.GenerationResult
    model: JointModel
    status: models.RunStatus


def run(
    jm: JointModel,
    *,
    max_candidates: int = 5,
    budget_seconds: float = 600.0,
    call_time_limit: float = 30.0,
    workers: int = 2,
    seed_conflicts: Optional[Sequence[Sequence[str]]] = None,
    progress: Optional[Callable[[str, dict], None]] = None,
) -> RepairOutcome:
    result = mcs.generate(
        jm,
        max_candidates=max_candidates,
        budget_seconds=budget_seconds,
        call_time_limit=call_time_limit,
        workers=workers,
        seed_conflicts=seed_conflicts,
        verify=True,
        progress=progress,
    )

    if result.n_candidates > 0:
        status = models.RunStatus.SUCCEEDED
    elif result.stop_reason == "instance_feasible":
        status = models.RunStatus.SUCCEEDED      # nothing to repair is an answer
    elif result.stop_reason in (
        "budget_seconds_exhausted",
        "initial_diagnosis_timeout",
    ):
        status = models.RunStatus.TIMEOUT
    else:
        status = models.RunStatus.FAILED

    return RepairOutcome(generation=result, model=jm, status=status)


def persist_candidates(
    db: Session,
    run_row: models.SolverRun,
    outcome: RepairOutcome,
    *,
    evaluate_cost: bool = True,
    time_limit: float = 60.0,
    workers: int = 2,
) -> List[models.RepairCandidate]:
    """Store each candidate, with its measured cost and relaxation magnitudes.

    Cost uses the instance's own soft-constraint weights. Relaxation magnitudes
    are stored separately because the instance format supplies no price for
    them, and inventing one is not an option.
    """
    jm = outcome.model
    rows: List[models.RepairCandidate] = []

    for cand in outcome.generation.candidates:
        cost_components = None
        magnitudes = None
        repair_cost = None
        affected = None

        if evaluate_cost:
            ev, _ = sol.solve_and_evaluate(
                jm, cand.keys, time_limit=time_limit, workers=workers
            )
            if ev.status in ("OPTIMAL", "FEASIBLE"):
                repair_cost = ev.efficiency.total
                cost_components = ev.efficiency.as_dict()
                magnitudes = ev.relaxation.as_dict()
                affected = len(ev.relaxation.unmet_by_student) or None

        row = models.RepairCandidate(
            run_id=run_row.id,
            ordinal=cand.ordinal,
            cardinality=cand.cardinality,
            verified_feasible=cand.feasible,
            minimality_checked=cand.minimality.verified,
            verified_minimal=cand.is_minimal,
            necessary_count=len(cand.minimality.necessary),
            redundant_count=len(cand.minimality.redundant),
            undetermined_count=len(cand.minimality.undetermined),
            solver_seconds=cand.solver_seconds + cand.minimality.seconds,
            affected_students=affected,
            repair_cost=repair_cost,
            cost_components=cost_components,
            relaxation_magnitudes=magnitudes,
        )
        db.add(row)
        db.flush()

        for key in cand.keys:
            r = jm.relaxables.get(key)
            if r is None:
                continue
            db.add(
                models.RepairMember(
                    repair_id=row.id,
                    relaxable_key=key,
                    family=_FAMILY[r.family],
                    description=r.description,
                )
            )
        rows.append(row)

    db.flush()
    return rows
