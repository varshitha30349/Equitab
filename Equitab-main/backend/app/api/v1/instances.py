"""
Instance endpoints: import, inspect, and launch pipeline stages.

Routes call services. No OR-Tools model construction happens here.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.db import models
from app.db.session import get_db
from app.schemas.common import Page
from app.schemas.domain import (
    DiagnoseRequest,
    InductionRequest,
    InstanceCreateSynthetic,
    InstanceDetail,
    InstanceImportResponse,
    InstanceSummary,
    InstanceVariantOut,
    JobAccepted,
    RepairCandidateDetail,
    RepairRequest,
    SolveRequest,
)
from app.services.solver import instance_adapter, solver_service
from app.services.solver.instance_adapter import InstanceRejected
from app.workers import tasks

router = APIRouter(prefix="/instances", tags=["instances"])

MAX_UPLOAD_BYTES = 64 * 1024 * 1024


# ---------------------------------------------------------------------------
# read
# ---------------------------------------------------------------------------

@router.get("", response_model=Page[InstanceSummary])
def list_instances(
    db: Session = Depends(get_db),
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> Page[InstanceSummary]:
    total = db.scalar(select(func.count()).select_from(models.Instance)) or 0
    rows = (
        db.execute(
            select(models.Instance)
            .order_by(models.Instance.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return Page[InstanceSummary](
        items=[InstanceSummary.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{instance_id}", response_model=InstanceDetail)
def get_instance(instance_id: str, db: Session = Depends(get_db)) -> InstanceDetail:
    row = db.get(models.Instance, instance_id)
    if row is None:
        raise HTTPException(status_code=404, detail="instance not found")
    return InstanceDetail.model_validate(row)


@router.get("/{instance_id}/variants", response_model=List[InstanceVariantOut])
def list_variants(
    instance_id: str, db: Session = Depends(get_db)
) -> List[InstanceVariantOut]:
    if db.get(models.Instance, instance_id) is None:
        raise HTTPException(status_code=404, detail="instance not found")
    rows = (
        db.execute(
            select(models.InstanceVariant)
            .where(models.InstanceVariant.instance_id == instance_id)
            .order_by(models.InstanceVariant.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [InstanceVariantOut.model_validate(r) for r in rows]


@router.get("/{instance_id}/repairs", response_model=List[RepairCandidateDetail])
def list_instance_repairs(
    instance_id: str, db: Session = Depends(get_db)
) -> List[RepairCandidateDetail]:
    """Every repair candidate generated for any variant of this instance."""
    if db.get(models.Instance, instance_id) is None:
        raise HTTPException(status_code=404, detail="instance not found")

    variant_ids = [
        v for (v,) in db.execute(
            select(models.InstanceVariant.id).where(
                models.InstanceVariant.instance_id == instance_id
            )
        ).all()
    ]
    if not variant_ids:
        return []
    run_ids = [
        r for (r,) in db.execute(
            select(models.SolverRun.id).where(
                models.SolverRun.variant_id.in_(variant_ids)
            )
        ).all()
    ]
    if not run_ids:
        return []
    rows = (
        db.execute(
            select(models.RepairCandidate)
            .where(models.RepairCandidate.run_id.in_(run_ids))
            .options(selectinload(models.RepairCandidate.members))
            .order_by(models.RepairCandidate.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [RepairCandidateDetail.model_validate(r) for r in rows]


# ---------------------------------------------------------------------------
# import
# ---------------------------------------------------------------------------

@router.post("", response_model=InstanceImportResponse, status_code=status.HTTP_201_CREATED)
async def upload_instance(
    db: Session = Depends(get_db),
    file: UploadFile = File(..., description="ITC-2019 instance XML"),
    name: Optional[str] = Form(default=None),
    description: Optional[str] = Form(default=None),
) -> InstanceImportResponse:
    """Parse, validate and store an uploaded instance.

    A malformed document is rejected with 422 and a specific reason. Schema
    warnings are stored and returned; they do not block import, because a
    tolerant parser plus a loud validator is what surfaces a format mismatch
    as a named problem rather than a silent misread.
    """
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"file exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit",
        )
    try:
        xml_text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422, detail=f"file is not valid UTF-8 text: {exc}"
        ) from exc

    try:
        result = instance_adapter.import_xml(
            db,
            xml_text,
            name=name or (file.filename or "uploaded instance"),
            source=models.InstanceSource.UPLOAD,
            description=description,
        )
    except InstanceRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    db.commit()
    row = db.get(models.Instance, result.instance_id)
    return InstanceImportResponse(
        instance_id=result.instance_id,
        name=row.name,
        source=row.source,
        summary=result.summary,
        parse_warnings=result.warnings,
    )


@router.post(
    "/synthetic",
    response_model=InstanceImportResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_synthetic(
    payload: InstanceCreateSynthetic, db: Session = Depends(get_db)
) -> InstanceImportResponse:
    """Generate a deterministic synthetic instance.

    Synthetic instances are development and scaling aids. They are marked
    `synthetic` on the row and are never reported as experimental findings.
    """
    params = payload.model_dump()
    name = params.pop("name")
    try:
        xml_text, config = instance_adapter.build_synthetic(params)
        result = instance_adapter.import_xml(
            db,
            xml_text,
            name=name,
            source=models.InstanceSource.SYNTHETIC,
            description="Generated synthetic instance (development aid, not a benchmark).",
            generator_config=config,
        )
    except (InstanceRejected, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    db.commit()
    row = db.get(models.Instance, result.instance_id)
    return InstanceImportResponse(
        instance_id=result.instance_id,
        name=row.name,
        source=row.source,
        summary=result.summary,
        parse_warnings=result.warnings,
    )


# ---------------------------------------------------------------------------
# pipeline stages
# ---------------------------------------------------------------------------

def _require_instance(db: Session, instance_id: str) -> models.Instance:
    row = db.get(models.Instance, instance_id)
    if row is None:
        raise HTTPException(status_code=404, detail="instance not found")
    return row


def _baseline_variant(db: Session, instance_id: str) -> models.InstanceVariant:
    """The untouched variant, created on first use."""
    existing = (
        db.execute(
            select(models.InstanceVariant).where(
                models.InstanceVariant.instance_id == instance_id,
                models.InstanceVariant.induction_method == models.InductionMethod.NONE,
            )
        )
        .scalars()
        .first()
    )
    if existing:
        return existing
    variant = models.InstanceVariant(
        instance_id=instance_id,
        label="original instance",
        induction_method=models.InductionMethod.NONE,
        induction_parameter=None,
        seed=0,
        feasibility=models.FeasibilityStatus.UNKNOWN,
    )
    db.add(variant)
    db.flush()
    return variant


def _resolve_variant(
    db: Session, instance_id: str, variant_id: Optional[str]
) -> models.InstanceVariant:
    if variant_id:
        variant = db.get(models.InstanceVariant, variant_id)
        if variant is None or variant.instance_id != instance_id:
            raise HTTPException(
                status_code=404, detail="variant not found for this instance"
            )
        return variant
    # default to the most recent infeasible variant, else the baseline
    infeasible = (
        db.execute(
            select(models.InstanceVariant)
            .where(
                models.InstanceVariant.instance_id == instance_id,
                models.InstanceVariant.feasibility
                == models.FeasibilityStatus.INFEASIBLE,
            )
            .order_by(models.InstanceVariant.created_at.desc())
        )
        .scalars()
        .first()
    )
    return infeasible or _baseline_variant(db, instance_id)


@router.post("/{instance_id}/solve", response_model=JobAccepted, status_code=202)
def solve_instance(
    instance_id: str, payload: SolveRequest, db: Session = Depends(get_db)
) -> JobAccepted:
    _require_instance(db, instance_id)
    variant = _baseline_variant(db, instance_id)
    run = solver_service.create_run(
        db,
        variant.id,
        models.RunStage.SOLVE,
        granularity=payload.granularity,
        time_limit=payload.time_limit_seconds,
        workers=payload.workers,
    )
    db.commit()
    async_result = tasks.solve_variant.delay(
        run.id, payload.time_limit_seconds, payload.workers
    )
    run.celery_task_id = async_result.id
    db.add(run)
    db.commit()
    return JobAccepted(
        run_id=run.id,
        variant_id=variant.id,
        task_id=async_result.id,
        stage=run.stage,
        status=run.status,
    )


@router.post("/{instance_id}/induce", response_model=JobAccepted, status_code=202)
def induce_instance(
    instance_id: str, payload: InductionRequest, db: Session = Depends(get_db)
) -> JobAccepted:
    """Create an infeasible variant from explicit parameters."""
    _require_instance(db, instance_id)
    try:
        parameter = payload.parameter()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    async_result = tasks.induce_infeasibility.delay(
        instance_id,
        payload.strategy.value,
        parameter,
        payload.seed,
        payload.time_limit_seconds,
    )
    # The variant and run are created inside the task, so that a worker outage
    # does not leave an orphan variant with no record of why it exists.
    return JobAccepted(
        run_id=async_result.id,
        variant_id=None,
        task_id=async_result.id,
        stage=models.RunStage.SOLVE,
        status=models.RunStatus.QUEUED,
    )


@router.post("/{instance_id}/diagnose", response_model=JobAccepted, status_code=202)
def diagnose_instance(
    instance_id: str, payload: DiagnoseRequest, db: Session = Depends(get_db)
) -> JobAccepted:
    _require_instance(db, instance_id)
    variant = _resolve_variant(db, instance_id, payload.variant_id)
    run = solver_service.create_run(
        db,
        variant.id,
        models.RunStage.DIAGNOSE,
        granularity=payload.diagnosis_granularity,
        method=payload.method,
        time_limit=payload.call_time_limit_seconds,
        workers=payload.workers,
    )
    db.commit()
    async_result = tasks.diagnose.delay(
        run.id,
        payload.diagnosis_granularity.value,
        payload.method,
        payload.call_time_limit_seconds,
        payload.budget_seconds,
        payload.workers,
    )
    run.celery_task_id = async_result.id
    db.add(run)
    db.commit()
    return JobAccepted(
        run_id=run.id,
        variant_id=variant.id,
        task_id=async_result.id,
        stage=run.stage,
        status=run.status,
    )


@router.post("/{instance_id}/repair", response_model=JobAccepted, status_code=202)
def repair_instance(
    instance_id: str, payload: RepairRequest, db: Session = Depends(get_db)
) -> JobAccepted:
    _require_instance(db, instance_id)
    variant = _resolve_variant(db, instance_id, payload.variant_id)
    run = solver_service.create_run(
        db,
        variant.id,
        models.RunStage.REPAIR,
        granularity=payload.granularity,
        time_limit=payload.call_time_limit_seconds,
        workers=payload.workers,
    )
    db.commit()
    async_result = tasks.generate_repairs.delay(
        run.id,
        payload.granularity.value,
        payload.max_candidates,
        payload.budget_seconds,
        payload.call_time_limit_seconds,
        payload.workers,
    )
    run.celery_task_id = async_result.id
    db.add(run)
    db.commit()
    return JobAccepted(
        run_id=run.id,
        variant_id=variant.id,
        task_id=async_result.id,
        stage=run.stage,
        status=run.status,
    )
