"""
Experiment endpoints.

Seven routes, matching the Phase 3 contract:

  POST   /experiments                  create from an inline config or a file
  GET    /experiments                  list
  GET    /experiments/{id}             one experiment, with its configuration
  POST   /experiments/{id}/run         hand the run to a worker
  GET    /experiments/{id}/progress    poll, rather than hold a connection
  GET    /experiments/{id}/results     records plus derived tables and caveats
  GET    /experiments/{id}/export      the raw JSONL and summary CSV paths

Plus GET /experiment-configs, which lists and validates the shipped
configurations so the console can offer only runnable ones.

Nothing here computes a research quantity. Read paths query the database and
recompute the derived tables from the stored records, so a table can never
drift from the records it claims to summarise.
"""

from __future__ import annotations

import os
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.db import models
from app.db.session import get_db
from app.schemas.domain import (
    ExperimentConfigFileOut,
    ExperimentCreate,
    ExperimentDetailOut,
    ExperimentProgress,
    ExperimentRecordOut,
    ExperimentResults,
    ExperimentSummaryOut,
)
from sqlalchemy.orm import Session

router = APIRouter(tags=["experiments"])


def _service():
    """Imported lazily so the module imports even if the repo layout moves."""
    from app.services.experiments import experiment_service

    return experiment_service


def _get(db: Session, experiment_id: str) -> models.Experiment:
    row = db.get(models.Experiment, experiment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="experiment not found")
    return row


# --- configurations --------------------------------------------------------

@router.get("/experiment-configs", response_model=List[ExperimentConfigFileOut])
def list_experiment_configs() -> List[ExperimentConfigFileOut]:
    """List experiments/configs/*.yaml, saying which are runnable and why not.

    A configuration that fails validation is listed with its error rather than
    hidden, so a broken file is visible instead of mysteriously absent.
    """
    svc = _service()
    out: List[ExperimentConfigFileOut] = []
    for name in svc.list_config_files():
        try:
            cfg = svc.build_config(svc.load_config_file(name))
            out.append(
                ExperimentConfigFileOut(
                    name=name, valid=True, n_cells=len(cfg.cells())
                )
            )
        except Exception as exc:
            out.append(
                ExperimentConfigFileOut(name=name, valid=False, error=str(exc))
            )
    return out


# --- create and list -------------------------------------------------------

@router.post(
    "/experiments",
    response_model=ExperimentDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def create_experiment(
    payload: ExperimentCreate, db: Session = Depends(get_db)
) -> ExperimentDetailOut:
    svc = _service()
    if bool(payload.config) == bool(payload.config_file):
        raise HTTPException(
            status_code=422,
            detail="supply exactly one of 'config' or 'config_file'",
        )
    try:
        raw = payload.config or svc.load_config_file(payload.config_file or "")
        row = svc.create(db, raw)
    except svc.ExperimentConfigInvalid as exc:
        # An incomplete configuration is refused here, not silently completed.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ExperimentDetailOut.model_validate(row)


@router.get("/experiments", response_model=List[ExperimentSummaryOut])
def list_experiments(
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=200),
    experiment_status: Optional[models.ExperimentStatus] = None,
) -> List[ExperimentSummaryOut]:
    stmt = select(models.Experiment).order_by(models.Experiment.created_at.desc())
    if experiment_status is not None:
        stmt = stmt.where(models.Experiment.status == experiment_status)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return [ExperimentSummaryOut.model_validate(r) for r in rows]


@router.get("/experiments/{experiment_id}", response_model=ExperimentDetailOut)
def get_experiment(
    experiment_id: str, db: Session = Depends(get_db)
) -> ExperimentDetailOut:
    return ExperimentDetailOut.model_validate(_get(db, experiment_id))


# --- run and poll ----------------------------------------------------------

@router.post("/experiments/{experiment_id}/run", response_model=ExperimentProgress)
def run_experiment(
    experiment_id: str, db: Session = Depends(get_db)
) -> ExperimentProgress:
    """Queue the run. The response is the queued state, not a result.

    If no broker is reachable the experiment stays DRAFT and the error says so,
    rather than reporting a queued run that nothing will pick up.
    """
    row = _get(db, experiment_id)
    if row.status == models.ExperimentStatus.RUNNING:
        raise HTTPException(status_code=409, detail="experiment is already running")

    from app.workers import tasks

    try:
        async_result = tasks.run_experiment.delay(row.id)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                f"could not queue the experiment: {type(exc).__name__}: {exc}. "
                f"The experiment was not started."
            ),
        ) from exc

    row.status = models.ExperimentStatus.QUEUED
    row.celery_task_id = async_result.id
    row.progress_stage = "queued"
    row.progress_percent = 0
    row.n_cells_done = 0
    db.commit()
    db.refresh(row)
    return ExperimentProgress(
        experiment_id=row.id,
        status=row.status,
        n_cells_planned=row.n_cells_planned,
        n_cells_done=row.n_cells_done,
        progress_stage=row.progress_stage,
        progress_percent=row.progress_percent,
    )


@router.get(
    "/experiments/{experiment_id}/progress", response_model=ExperimentProgress
)
def experiment_progress(
    experiment_id: str, db: Session = Depends(get_db)
) -> ExperimentProgress:
    row = _get(db, experiment_id)
    return ExperimentProgress(
        experiment_id=row.id,
        status=row.status,
        n_cells_planned=row.n_cells_planned,
        n_cells_done=row.n_cells_done,
        progress_stage=row.progress_stage,
        progress_percent=row.progress_percent,
        error_message=row.error_message,
    )


# --- results ---------------------------------------------------------------

@router.get("/experiments/{experiment_id}/results", response_model=ExperimentResults)
def experiment_results(
    experiment_id: str, db: Session = Depends(get_db)
) -> ExperimentResults:
    svc = _service()
    row = _get(db, experiment_id)
    rows = svc.records(db, experiment_id)
    derived = svc.summary(db, experiment_id)
    return ExperimentResults(
        experiment_id=row.id,
        status=row.status,
        commit_hash=row.commit_hash,
        working_tree_dirty=row.working_tree_dirty,
        n_records=len(rows),
        caveats=derived.get("caveats", []),
        instances=derived.get("instances", []),
        comparison=derived.get("comparison", []),
        lambda_sweep=derived.get("lambda_sweep", []),
        scale=derived.get("scale", []),
        price_of_equitable_repair=derived.get("price_of_equitable_repair", []),
        records=[ExperimentRecordOut.model_validate(r) for r in rows],
    )


@router.get("/experiments/{experiment_id}/export")
def experiment_export(experiment_id: str, db: Session = Depends(get_db)) -> dict:
    """Where the authoritative artefacts are, and whether they are still there.

    The JSONL file under results/raw/ is the record of measurement; these rows
    are a mirror of it. If the file has been moved the response says so rather
    than implying the database copy is the original.
    """
    row = _get(db, experiment_id)
    paths = {
        "raw_jsonl": row.raw_path,
        "summary_json": row.summary_json_path,
        "summary_csv": row.summary_csv_path,
        "log": row.log_path,
    }
    return {
        "experiment_id": row.id,
        "commit_hash": row.commit_hash,
        "working_tree_dirty": row.working_tree_dirty,
        "runner_experiment_id": row.runner_experiment_id,
        "paths": paths,
        "present": {
            k: (bool(v) and os.path.isfile(v)) for k, v in paths.items()
        },
        "note": (
            "The raw JSONL file is the authoritative record of measurement. "
            "The database rows mirror it. A path reported absent means the "
            "file has been moved or deleted, not that the measurement never "
            "happened."
        ),
    }
