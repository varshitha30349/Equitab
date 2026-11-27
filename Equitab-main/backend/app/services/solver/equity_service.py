"""
Incidence attribution and equitable evaluation.

Attribution constants are modelling assumptions. They arrive as parameters,
are persisted with every evaluation, and are never hidden in code.

PoER is reported with a machine-readable status so that a zero baseline becomes
"undefined" rather than NaN or infinity. Nothing unrenderable reaches the API.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models
from app.services.solver import SOLVER_ROOT  # noqa: F401 - sets sys.path

from equitab_solver import equity, incidence, solution as sol  # noqa: E402
from equitab_solver.model import JointModel  # noqa: E402

DEFAULT_LAMBDAS = (0.0, 0.25, 0.5, 0.75, 1.0)


@dataclass
class IncidenceOutcome:
    vector: incidence.IncidenceVector
    efficiency: Optional[float]


def compute_incidence(
    jm: JointModel,
    relaxed_keys: Sequence[str],
    constants: Optional[Dict[str, float]] = None,
    course_weight: Optional[Dict[str, float]] = None,
    time_limit: float = 60.0,
    workers: int = 2,
) -> IncidenceOutcome:
    """Solve with the repair applied, then attribute burden to students."""
    k = incidence.AttributionConstants(**(constants or {}))
    evaluation, _ = sol.solve_and_evaluate(
        jm, relaxed_keys, time_limit=time_limit, workers=workers
    )
    if evaluation.status not in ("OPTIMAL", "FEASIBLE"):
        raise ValueError(
            f"the repair did not yield a feasible solution (status {evaluation.status}); "
            "incidence is undefined"
        )
    vector = incidence.compute(jm, evaluation, k, course_weight)
    return IncidenceOutcome(vector=vector, efficiency=evaluation.efficiency.total)


def persist_incidence(
    db: Session, repair: models.RepairCandidate, outcome: IncidenceOutcome
) -> List[models.IncidenceRecord]:
    """Replace any prior incidence for this repair with the freshly computed one."""
    db.query(models.IncidenceRecord).filter(
        models.IncidenceRecord.repair_id == repair.id
    ).delete(synchronize_session=False)

    rows: List[models.IncidenceRecord] = []
    for s in outcome.vector.students:
        row = models.IncidenceRecord(
            repair_id=repair.id,
            student_ref=s.student_id,
            burden=s.burden,
            breakdown=s.breakdown() or None,
        )
        db.add(row)
        rows.append(row)

    repair.total_incidence = outcome.vector.total
    repair.worst_incidence = outcome.vector.worst
    repair.gini = equity.gini(outcome.vector.values)
    repair.affected_students = outcome.vector.affected_count
    if outcome.efficiency is not None:
        repair.repair_cost = outcome.efficiency
    db.add(repair)
    db.flush()
    return rows


def evaluate_equity(
    db: Session,
    repair: models.RepairCandidate,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
    scheme: str = "decreasing",
    custom_weights: Optional[Sequence[float]] = None,
    constants: Optional[Dict[str, float]] = None,
) -> List[models.EquityEvaluation]:
    """Evaluate OWA, the lambda objective and PoER across a lambda sweep.

    Reads the stored incidence rather than recomputing it, so an evaluation
    always refers to a specific, inspectable incidence vector.
    """
    records = (
        db.execute(
            select(models.IncidenceRecord).where(
                models.IncidenceRecord.repair_id == repair.id
            )
        )
        .scalars()
        .all()
    )
    if not records:
        raise ValueError(
            "no incidence recorded for this repair; compute incidence first"
        )

    values = [r.burden for r in records]
    efficiency = repair.repair_cost
    if efficiency is None:
        raise ValueError("repair has no measured cost; cannot evaluate the objective")

    weight_scheme = equity.WeightScheme(scheme)

    db.query(models.EquityEvaluation).filter(
        models.EquityEvaluation.repair_id == repair.id
    ).delete(synchronize_session=False)

    # PoER is measured against the efficiency of the lambda = 0 selection.
    baseline = _baseline_efficiency(db, repair)

    rows: List[models.EquityEvaluation] = []
    for lam in lambdas:
        ev = equity.evaluate(
            values,
            efficiency=efficiency,
            lambda_value=lam,
            scheme=weight_scheme,
            custom_weights=custom_weights,
        )
        poer = equity.price_of_equitable_repair(efficiency, baseline)
        row = models.EquityEvaluation(
            repair_id=repair.id,
            lambda_value=lam,
            owa_weights_label=weight_scheme.value,
            retained_levels=None,
            owa_value=ev.owa_value,
            efficiency_value=ev.efficiency_value,
            combined_value=ev.combined_value,
            price_of_equitable_repair=poer.value,
            poer_status=poer.status.value,
            worst_case_incidence=ev.worst_case_incidence,
            total_incidence=ev.total_incidence,
            mean_incidence=ev.mean_incidence,
            gini=ev.gini_value,
            tail_levels=ev.tail_levels,
            attribution_constants=(
                constants or incidence.AttributionConstants().as_dict()
            ),
        )
        db.add(row)
        rows.append(row)

    db.flush()
    return rows


def _baseline_efficiency(
    db: Session, repair: models.RepairCandidate
) -> Optional[float]:
    """Efficiency of the cheapest repair in the same run.

    That is the lambda = 0 selection: pure efficiency, which is what a
    penalty-based method would have returned.
    """
    rows = (
        db.execute(
            select(models.RepairCandidate).where(
                models.RepairCandidate.run_id == repair.run_id,
                models.RepairCandidate.repair_cost.is_not(None),
            )
        )
        .scalars()
        .all()
    )
    costs = [r.repair_cost for r in rows if r.repair_cost is not None]
    return min(costs) if costs else None


def select_repair(
    db: Session, run_id: str, lambda_value: float
) -> Optional[models.RepairCandidate]:
    """Pick the repair minimising the combined objective at this lambda.

    Returns None when no candidate in the run has both a cost and an evaluation.
    """
    candidates = (
        db.execute(
            select(models.RepairCandidate).where(
                models.RepairCandidate.run_id == run_id
            )
        )
        .scalars()
        .all()
    )
    best = None
    best_value = None
    for cand in candidates:
        ev = (
            db.execute(
                select(models.EquityEvaluation).where(
                    models.EquityEvaluation.repair_id == cand.id,
                    models.EquityEvaluation.lambda_value == lambda_value,
                )
            )
            .scalars()
            .first()
        )
        if ev is None:
            continue
        if best_value is None or ev.combined_value < best_value:
            best_value = ev.combined_value
            best = cand
    return best
