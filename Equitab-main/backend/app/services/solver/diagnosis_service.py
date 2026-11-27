"""
Diagnosis: run a strategy, persist the conflicts it found.

The four conflict structures are kept distinct. What CP-SAT returns is a core,
not a MUS; only a set-inclusion-minimal subset is recorded as a MUS, and the
raw core size is stored alongside so the reduction (or lack of it) stays visible.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from sqlalchemy.orm import Session

from app.db import models
from app.services.solver import SOLVER_ROOT  # noqa: F401 - sets sys.path

from equitab_solver import strategies  # noqa: E402
from equitab_solver.instance import Instance as SolverInstance  # noqa: E402
from equitab_solver.model import JointModel  # noqa: E402

_GRANULARITY = {
    models.Granularity.COURSE: strategies.Granularity.COURSE,
    models.Granularity.STUDENT: strategies.Granularity.STUDENT,
    models.Granularity.TWO_LEVEL: strategies.Granularity.TWO_LEVEL,
}

_FAMILY = {
    "class_limit": models.ConstraintFamily.CLASS_LIMIT,
    "room_capacity": models.ConstraintFamily.ROOM_CAPACITY,
    "availability": models.ConstraintFamily.AVAILABILITY,
    "course_demand": models.ConstraintFamily.COURSE_DEMAND,
}


@dataclass
class DiagnosisOutcome:
    result: strategies.StrategyResult
    model: JointModel
    status: models.RunStatus


def run(
    inst: SolverInstance,
    granularity: models.Granularity,
    method: str = "deletion",
    call_time_limit: float = 30.0,
    budget_seconds: float = 900.0,
    workers: int = 2,
    progress: Optional[Callable[[str, dict], None]] = None,
) -> DiagnosisOutcome:
    result, jm = strategies.diagnose(
        inst,
        strategy=_GRANULARITY[granularity],
        method=method,
        call_time_limit=call_time_limit,
        budget_seconds=budget_seconds,
        workers=workers,
        progress=progress,
    )

    if result.status == "MUS":
        status = models.RunStatus.SUCCEEDED
    elif result.status == "FEASIBLE":
        status = models.RunStatus.SUCCEEDED      # nothing to diagnose is a real answer
    elif result.status == "TIMEOUT":
        status = models.RunStatus.TIMEOUT        # never recorded as a failure
    else:
        status = models.RunStatus.FAILED

    return DiagnosisOutcome(result=result, model=jm, status=status)


def persist_conflicts(
    db: Session,
    run_row: models.SolverRun,
    outcome: DiagnosisOutcome,
) -> List[models.Conflict]:
    """Write each level's MUS, with provenance, as its own conflict row."""
    jm = outcome.model
    created: List[models.Conflict] = []

    levels = [(1, outcome.result.level_1), (2, outcome.result.level_2)]
    ordinal = 0
    for level_no, level in levels:
        if level is None or level.status != "MUS" or not level.mus_keys:
            continue
        conflict = models.Conflict(
            run_id=run_row.id,
            ordinal=ordinal,
            core_size=level.core_size,
            mus_size=level.mus_size,
            minimised=True,
            level=level_no,
            granularity=run_row.granularity,
        )
        db.add(conflict)
        db.flush()
        # Provenance is captured per level. Looking the keys up in the final
        # model would silently drop every level-1 member, because the refined
        # model does not contain course-granularity keys.
        for p in level.mus_provenance:
            db.add(
                models.ConflictMember(
                    conflict_id=conflict.id,
                    relaxable_key=p["key"],
                    family=_FAMILY[p["family"]],
                    description=p["description"],
                    class_ref=p.get("class_id"),
                    course_ref=p.get("course_id"),
                    student_ref=p.get("student_id"),
                    room_ref=p.get("room_id"),
                )
            )
        created.append(conflict)
        ordinal += 1

    db.flush()
    return created
