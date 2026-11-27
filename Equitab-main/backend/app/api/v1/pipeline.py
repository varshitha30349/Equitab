"""Runs, diagnosis, repairs, equity and dashboard endpoints.

Read paths query the database. Nothing here invents a value: a field that the
pipeline has not computed is returned as null, and the frontend renders that as
an explicit empty state.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import models
from app.db.session import get_db
from app.schemas.domain import (
    ConflictOut,
    DashboardMetrics,
    DiagnosisSummary,
    EquityEvaluationDetail,
    EquityEvaluationOut,
    EquityRequest,
    IncidenceRecordOut,
    IncidenceRequest,
    InstanceSummary,
    InstanceVariantOut,
    JobAccepted,
    RepairCandidateDetail,
    RepairCandidateOut,
    RepairGenerationSummary,
    RunProgress,
    SolverRunOut,
)
from app.workers import tasks

router = APIRouter(tags=["pipeline"])


# --- runs ------------------------------------------------------------------

@router.get("/runs", response_model=List[SolverRunOut])
def list_runs(
    db: Session = Depends(get_db),
    variant_id: Optional[str] = None,
    limit: int = Query(default=25, ge=1, le=200),
) -> List[SolverRunOut]:
    stmt = select(models.SolverRun).order_by(models.SolverRun.created_at.desc())
    if variant_id:
        stmt = stmt.where(models.SolverRun.variant_id == variant_id)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return [SolverRunOut.model_validate(r) for r in rows]


@router.get("/runs/{run_id}", response_model=SolverRunOut)
def get_run(run_id: str, db: Session = Depends(get_db)) -> SolverRunOut:
    row = db.get(models.SolverRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    return SolverRunOut.model_validate(row)


@router.get("/runs/{run_id}/progress", response_model=RunProgress)
def run_progress(run_id: str, db: Session = Depends(get_db)) -> RunProgress:
    """Polled by the UI. Progress is persisted, so no socket is held open."""
    row = db.get(models.SolverRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    return RunProgress(
        run_id=row.id,
        stage=row.stage,
        status=row.status,
        progress_stage=row.progress_stage,
        progress_percent=row.progress_percent,
        progress_detail=row.progress_detail,
        wall_seconds=row.wall_seconds,
        error_message=row.error_message,
    )


@router.get("/runs/{run_id}/schedule")
def run_schedule(run_id: str, db: Session = Depends(get_db)) -> dict:
    """The schedule a solve produced, or an explicit not-available marker."""
    row = db.get(models.SolverRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    if not row.extra or "classes" not in (row.extra or {}):
        return {"status": "NOT_AVAILABLE", "reason": "no schedule recorded for this run"}
    return row.extra


@router.get("/diagnosis/{run_id}", response_model=DiagnosisSummary)
def diagnosis_summary(run_id: str, db: Session = Depends(get_db)) -> DiagnosisSummary:
    """Per-level measurements for a diagnosis run, with its conflicts."""
    row = db.get(models.SolverRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    conflicts = (
        db.execute(
            select(models.Conflict)
            .where(models.Conflict.run_id == run_id)
            .options(selectinload(models.Conflict.members))
            .order_by(models.Conflict.ordinal)
        )
        .scalars()
        .all()
    )
    total = None
    if row.level_1_seconds is not None:
        total = row.level_1_seconds + (row.level_2_seconds or 0.0)
    return DiagnosisSummary(
        run_id=row.id,
        status=row.status,
        granularity=row.granularity,
        method=row.method,
        level_1_runtime=row.level_1_seconds,
        level_2_runtime=row.level_2_seconds,
        total_runtime=total,
        level_1_mus_size=row.level_1_mus_size,
        level_2_mus_size=row.level_2_mus_size,
        implicated_courses=row.implicated_courses,
        solver_calls=row.solver_calls,
        conflicts=[ConflictOut.model_validate(c) for c in conflicts],
    )


@router.get("/repairs/run/{run_id}", response_model=RepairGenerationSummary)
def repair_generation_summary(
    run_id: str, db: Session = Depends(get_db)
) -> RepairGenerationSummary:
    row = db.get(models.SolverRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    rows = (
        db.execute(
            select(models.RepairCandidate)
            .where(models.RepairCandidate.run_id == run_id)
            .options(selectinload(models.RepairCandidate.members))
            .order_by(models.RepairCandidate.ordinal)
        )
        .scalars()
        .all()
    )
    return RepairGenerationSummary(
        run_id=row.id,
        status=row.status,
        exhaustive=row.exhaustive,
        stop_reason=row.stop_reason,
        solver_calls=row.solver_calls,
        wall_seconds=row.wall_seconds,
        candidates=[RepairCandidateDetail.model_validate(r) for r in rows],
    )


@router.get("/repairs/{repair_id}/incidence", response_model=List[IncidenceRecordOut])
def get_incidence(repair_id: str, db: Session = Depends(get_db)) -> List[IncidenceRecordOut]:
    if db.get(models.RepairCandidate, repair_id) is None:
        raise HTTPException(status_code=404, detail="repair candidate not found")
    rows = (
        db.execute(
            select(models.IncidenceRecord)
            .where(models.IncidenceRecord.repair_id == repair_id)
            .order_by(models.IncidenceRecord.burden.desc())
        )
        .scalars()
        .all()
    )
    return [IncidenceRecordOut.model_validate(r) for r in rows]


@router.post("/repairs/{repair_id}/incidence", response_model=JobAccepted, status_code=202)
def compute_incidence(
    repair_id: str, payload: IncidenceRequest, db: Session = Depends(get_db)
) -> JobAccepted:
    """Attribute repair burden to students, then evaluate equity at lambda 0.

    Incidence and equity share a task because an equity evaluation without a
    specific incidence vector behind it would not be inspectable.
    """
    repair = db.get(models.RepairCandidate, repair_id)
    if repair is None:
        raise HTTPException(status_code=404, detail="repair candidate not found")
    async_result = tasks.evaluate_equity.delay(
        repair_id,
        [0.0],
        "decreasing",
        payload.attribution_constants.model_dump(),
        payload.granularity.value,
        payload.time_limit_seconds,
    )
    parent = db.get(models.SolverRun, repair.run_id)
    return JobAccepted(
        run_id=async_result.id,
        variant_id=parent.variant_id if parent else None,
        task_id=async_result.id,
        stage=models.RunStage.EQUITY,
        status=models.RunStatus.QUEUED,
    )


@router.post("/repairs/{repair_id}/equity", response_model=JobAccepted, status_code=202)
def compute_equity(
    repair_id: str, payload: EquityRequest, db: Session = Depends(get_db)
) -> JobAccepted:
    repair = db.get(models.RepairCandidate, repair_id)
    if repair is None:
        raise HTTPException(status_code=404, detail="repair candidate not found")
    if payload.scheme == "custom" and not payload.custom_weights:
        raise HTTPException(
            status_code=422, detail="custom scheme requires custom_weights"
        )
    async_result = tasks.evaluate_equity.delay(
        repair_id,
        payload.lambdas,
        payload.scheme,
        payload.attribution_constants.model_dump(),
        payload.granularity.value,
    )
    parent = db.get(models.SolverRun, repair.run_id)
    return JobAccepted(
        run_id=async_result.id,
        variant_id=parent.variant_id if parent else None,
        task_id=async_result.id,
        stage=models.RunStage.EQUITY,
        status=models.RunStatus.QUEUED,
    )


@router.get("/repairs/{repair_id}/equity", response_model=List[EquityEvaluationDetail])
def get_equity(repair_id: str, db: Session = Depends(get_db)) -> List[EquityEvaluationDetail]:
    if db.get(models.RepairCandidate, repair_id) is None:
        raise HTTPException(status_code=404, detail="repair candidate not found")
    rows = (
        db.execute(
            select(models.EquityEvaluation)
            .where(models.EquityEvaluation.repair_id == repair_id)
            .order_by(models.EquityEvaluation.lambda_value)
        )
        .scalars()
        .all()
    )
    return [EquityEvaluationDetail.model_validate(r) for r in rows]


# --- diagnosis -------------------------------------------------------------

@router.get("/diagnosis/{run_id}/conflicts", response_model=List[ConflictOut])
def list_conflicts(run_id: str, db: Session = Depends(get_db)) -> List[ConflictOut]:
    if db.get(models.SolverRun, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    rows = (
        db.execute(
            select(models.Conflict)
            .where(models.Conflict.run_id == run_id)
            .options(selectinload(models.Conflict.members))
            .order_by(models.Conflict.ordinal)
        )
        .scalars()
        .all()
    )
    return [ConflictOut.model_validate(r) for r in rows]


# --- repairs ---------------------------------------------------------------

@router.get("/repairs/{run_id}", response_model=List[RepairCandidateOut])
def list_repairs(run_id: str, db: Session = Depends(get_db)) -> List[RepairCandidateOut]:
    if db.get(models.SolverRun, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    rows = (
        db.execute(
            select(models.RepairCandidate)
            .where(models.RepairCandidate.run_id == run_id)
            .options(selectinload(models.RepairCandidate.members))
            .order_by(models.RepairCandidate.ordinal)
        )
        .scalars()
        .all()
    )
    return [RepairCandidateOut.model_validate(r) for r in rows]


# --- equity ----------------------------------------------------------------

@router.get("/equity/{repair_id}", response_model=List[EquityEvaluationOut])
def list_equity(repair_id: str, db: Session = Depends(get_db)) -> List[EquityEvaluationOut]:
    if db.get(models.RepairCandidate, repair_id) is None:
        raise HTTPException(status_code=404, detail="repair candidate not found")
    rows = (
        db.execute(
            select(models.EquityEvaluation)
            .where(models.EquityEvaluation.repair_id == repair_id)
            .order_by(models.EquityEvaluation.lambda_value)
        )
        .scalars()
        .all()
    )
    return [EquityEvaluationOut.model_validate(r) for r in rows]


# --- dashboard -------------------------------------------------------------

@router.get("/dashboard", response_model=DashboardMetrics)
def dashboard(
    db: Session = Depends(get_db), instance_id: Optional[str] = None
) -> DashboardMetrics:
    """Aggregate the current state of the pipeline.

    Returns an all-null payload when nothing has been computed. That is a
    correct answer, not an error, and the UI shows it as an empty state.
    """
    stmt = select(models.Instance).order_by(models.Instance.created_at.desc())
    if instance_id:
        stmt = stmt.where(models.Instance.id == instance_id)
    instance = db.execute(stmt.limit(1)).scalars().first()

    if instance is None:
        return DashboardMetrics(recent_runs=[])

    variant = (
        db.execute(
            select(models.InstanceVariant)
            .where(models.InstanceVariant.instance_id == instance.id)
            .order_by(models.InstanceVariant.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )

    recent = (
        db.execute(
            select(models.SolverRun)
            .order_by(models.SolverRun.created_at.desc())
            .limit(8)
        )
        .scalars()
        .all()
    )

    n_conflicts: Optional[int] = None
    n_repairs: Optional[int] = None
    family_dist: Dict[str, int] = {}
    worst: Optional[float] = None
    owa: Optional[float] = None
    cost: Optional[float] = None
    seconds: Optional[float] = None

    if variant is not None:
        run_ids = [
            r.id
            for r in db.execute(
                select(models.SolverRun).where(
                    models.SolverRun.variant_id == variant.id
                )
            )
            .scalars()
            .all()
        ]
        if run_ids:
            n_conflicts = db.scalar(
                select(func.count())
                .select_from(models.Conflict)
                .where(models.Conflict.run_id.in_(run_ids))
            )
            n_repairs = db.scalar(
                select(func.count())
                .select_from(models.RepairCandidate)
                .where(models.RepairCandidate.run_id.in_(run_ids))
            )
            seconds = db.scalar(
                select(func.sum(models.SolverRun.wall_seconds)).where(
                    models.SolverRun.id.in_(run_ids)
                )
            )
            for family, count in db.execute(
                select(
                    models.ConflictMember.family, func.count()
                )
                .join(models.Conflict, models.Conflict.id == models.ConflictMember.conflict_id)
                .where(models.Conflict.run_id.in_(run_ids))
                .group_by(models.ConflictMember.family)
            ).all():
                family_dist[getattr(family, "value", str(family))] = count

            best = (
                db.execute(
                    select(models.RepairCandidate)
                    .where(models.RepairCandidate.run_id.in_(run_ids))
                    .order_by(models.RepairCandidate.ordinal)
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if best is not None:
                worst = best.worst_incidence
                cost = best.repair_cost
                ev = (
                    db.execute(
                        select(models.EquityEvaluation)
                        .where(models.EquityEvaluation.repair_id == best.id)
                        .order_by(models.EquityEvaluation.lambda_value)
                        .limit(1)
                    )
                    .scalars()
                    .first()
                )
                if ev is not None:
                    owa = ev.owa_value

    return DashboardMetrics(
        instance=InstanceSummary.model_validate(instance),
        variant=InstanceVariantOut.model_validate(variant) if variant else None,
        feasibility=variant.feasibility if variant else models.FeasibilityStatus.UNKNOWN,
        n_students=instance.n_students,
        n_courses=instance.n_courses,
        n_classes=instance.n_classes,
        n_conflict_pairs=instance.n_conflict_pairs,
        n_conflicts=n_conflicts,
        n_repair_candidates=n_repairs,
        worst_incidence=worst,
        owa_value=owa,
        repair_cost=cost,
        solver_seconds=seconds,
        conflict_family_distribution=family_dist,
        recent_runs=[SolverRunOut.model_validate(r) for r in recent],
    )
