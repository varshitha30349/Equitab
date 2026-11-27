"""
Create, run and read experiments.

WHAT THIS DOES NOT DO
---------------------
It does not decide anything about an experiment. It does not choose a budget,
fill a missing parameter, average a figure or suppress a failed cell. The
configuration is validated by experiments.config and rejected if incomplete;
the measurement is produced by experiments.runner; the aggregation is produced
by experiments.summarize. This module moves data between those and the
database.

STATUS OF A FINISHED EXPERIMENT
-------------------------------
succeeded  every cell produced a measurement, including timeouts and
           unrepaired cases -- those are results
partial    at least one cell raised an exception
failed     the run itself could not proceed

A partial experiment keeps the records it produced. Discarding them to make a
clean table would bias the table towards the cheap cases.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import models
from app.services.experiments import RESULTS_ROOT, REPO_ROOT

from experiments import config as config_mod
from experiments import record as record_mod
from experiments import runner as runner_mod
from experiments import summarize as summarize_mod

Progress = Optional[Callable[[str, Dict[str, Any]], None]]


class ExperimentConfigInvalid(ValueError):
    """The stored configuration is not runnable. Raised, never patched."""


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------

def build_config(raw: Dict[str, Any]) -> config_mod.ExperimentConfig:
    try:
        return config_mod.from_dict(raw)
    except config_mod.ConfigError as exc:
        raise ExperimentConfigInvalid(str(exc)) from exc


def create(db: Session, raw_config: Dict[str, Any]) -> models.Experiment:
    """Validate a configuration and store it verbatim.

    Validation happens here so an unrunnable experiment is refused at creation
    rather than discovered by a worker an hour later.
    """
    cfg = build_config(raw_config)
    row = models.Experiment(
        name=cfg.name,
        description=cfg.description or None,
        status=models.ExperimentStatus.DRAFT,
        config=raw_config,
        ablation=cfg.ablation,
        n_cells_planned=len(cfg.cells()),
        n_cells_done=0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def load_config_file(path: str) -> Dict[str, Any]:
    """Read one of experiments/configs/*.yaml into a plain dict.

    Only files under the repository's experiments/configs directory are
    accepted, so an API caller cannot point the runner at an arbitrary path.
    """
    import os

    base = (REPO_ROOT / "experiments" / "configs").resolve()
    candidate = (base / os.path.basename(path)).resolve()
    if candidate.parent != base or not candidate.is_file():
        raise ExperimentConfigInvalid(
            f"no configuration named {os.path.basename(path)!r} under "
            f"experiments/configs"
        )
    import yaml

    with open(candidate, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def list_config_files() -> List[str]:
    base = REPO_ROOT / "experiments" / "configs"
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.glob("*.yaml"))


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------

_RECORD_FIELDS = set(record_mod.ExperimentRecord.field_names())
_ROW_FIELDS = set(models.ExperimentRecordRow.__table__.columns.keys())
# record.py and the ORM row were written to mirror each other; this is the
# intersection actually copied. Anything in one and not the other is reported
# by test_experiments.py rather than silently dropped.
_COPIED_FIELDS = sorted(
    (_RECORD_FIELDS & _ROW_FIELDS)
    - {"id", "experiment_id", "created_at", "updated_at"}
)


def _to_row(experiment_id: str, rec: record_mod.ExperimentRecord) -> models.ExperimentRecordRow:
    data = rec.as_dict()
    kwargs: Dict[str, Any] = {"experiment_id": experiment_id}
    for name in _COPIED_FIELDS:
        kwargs[name] = data.get(name)
    # enum columns take their value form
    kwargs["method"] = models.ExperimentMethod(rec.method)
    kwargs["status"] = models.RecordStatus(rec.status)
    if rec.diagnosis_granularity:
        kwargs["diagnosis_granularity"] = models.Granularity(rec.diagnosis_granularity)
    return models.ExperimentRecordRow(**kwargs)


def execute(
    db: Session,
    experiment: models.Experiment,
    progress: Progress = None,
    results_root: Optional[str] = None,
) -> models.Experiment:
    """Run an experiment to completion and persist its records.

    Synchronous by design: the Celery task is a thin wrapper around this, and
    the same function is what a test or a script calls. Progress is written to
    the row as it goes so the UI can poll instead of holding a connection open.
    """
    cfg = build_config(experiment.config)

    experiment.status = models.ExperimentStatus.RUNNING
    experiment.n_cells_planned = len(cfg.cells())
    experiment.n_cells_done = 0
    experiment.progress_stage = "starting"
    experiment.progress_percent = 0
    db.commit()

    def on_progress(stage: str, data: Dict[str, Any]) -> None:
        if stage == "cell_done":
            total = data.get("total") or experiment.n_cells_planned or 1
            done = int(data.get("index", 0)) + 1
            experiment.n_cells_done = done
            experiment.progress_stage = str(data.get("tag") or stage)
            experiment.progress_percent = int(round(100.0 * done / total))
            db.commit()
        elif stage == "cell_start":
            experiment.progress_stage = str(data.get("tag") or stage)
            db.commit()
        if progress:
            progress(stage, data)

    try:
        art = runner_mod.run_experiment(
            cfg,
            out_root=results_root or RESULTS_ROOT,
            base_dir=str(REPO_ROOT),
            progress=on_progress,
            echo=False,
        )
    except Exception as exc:
        experiment.status = models.ExperimentStatus.FAILED
        experiment.error_message = f"{type(exc).__name__}: {exc}"
        db.commit()
        raise

    for rec in art.records:
        db.add(_to_row(experiment.id, rec))

    n_errors = sum(1 for r in art.records if r.status == record_mod.STATUS_ERROR)
    experiment.status = (
        models.ExperimentStatus.PARTIAL
        if n_errors
        else models.ExperimentStatus.SUCCEEDED
    )
    experiment.runner_experiment_id = art.experiment_id
    experiment.commit_hash = art.commit
    experiment.working_tree_dirty = art.dirty
    experiment.environment = record_mod.environment()
    experiment.started_at = art.started_at
    experiment.finished_at = art.finished_at
    experiment.wall_seconds = art.seconds
    experiment.raw_path = art.raw_path
    experiment.log_path = art.log_path
    experiment.summary_json_path = art.summary_json_path
    experiment.summary_csv_path = art.summary_csv_path
    experiment.summary = summarize_mod.summarise(art.records, run=art.as_dict())
    experiment.n_cells_done = len(art.records)
    experiment.progress_stage = "finished"
    experiment.progress_percent = 100
    if n_errors:
        experiment.error_message = (
            f"{n_errors} of {len(art.records)} cells raised; their records are "
            f"retained with status 'error'"
        )
    db.commit()
    db.refresh(experiment)
    return experiment


# ---------------------------------------------------------------------------
# read
# ---------------------------------------------------------------------------

def records(db: Session, experiment_id: str) -> List[models.ExperimentRecordRow]:
    stmt = (
        select(models.ExperimentRecordRow)
        .where(models.ExperimentRecordRow.experiment_id == experiment_id)
        .order_by(
            models.ExperimentRecordRow.n_students,
            models.ExperimentRecordRow.method,
            models.ExperimentRecordRow.diagnosis_granularity,
            models.ExperimentRecordRow.lambda_value,
            models.ExperimentRecordRow.run_index,
        )
    )
    return list(db.execute(stmt).scalars().all())


def _row_to_record(row: models.ExperimentRecordRow) -> record_mod.ExperimentRecord:
    data: Dict[str, Any] = {}
    for name in _COPIED_FIELDS:
        value = getattr(row, name, None)
        if hasattr(value, "value"):          # enum column
            value = value.value
        data[name] = value
    data["method"] = row.method.value
    data["status"] = row.status.value
    data["experiment_id"] = row.experiment_id
    if row.diagnosis_granularity is not None:
        data["diagnosis_granularity"] = row.diagnosis_granularity.value
    data.setdefault("record_id", row.record_id)
    data.setdefault("config_name", row.config_name)
    return record_mod.ExperimentRecord.from_dict(data)


def summary(db: Session, experiment_id: str) -> Dict[str, Any]:
    """Recompute the summary from the stored rows.

    Recomputed rather than read back, so the tables shown can never drift from
    the records they claim to aggregate.
    """
    rows = records(db, experiment_id)
    recs = [_row_to_record(r) for r in rows]
    return summarize_mod.summarise(recs)


def counts(db: Session) -> Dict[str, int]:
    stmt = select(models.Experiment.status, func.count()).group_by(
        models.Experiment.status
    )
    return {s.value: n for s, n in db.execute(stmt).all()}
