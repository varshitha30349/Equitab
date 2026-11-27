"""
EQUITAB pipeline tasks.

Each task opens a session, calls the service layer, persists, and reports
progress. Business logic lives in app/services/solver, not here.

Status discipline, enforced throughout:
  TIMEOUT is never recorded as FAILED.
  INFEASIBLE is never raised as an exception — it is the informative outcome.
  A value that was not computed is left null, never defaulted to zero.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from celery.utils.log import get_task_logger

from app.db import models
from app.db.session import SessionLocal
from app.services.solver import (
    diagnosis_service,
    equity_service,
    instance_adapter,
    repair_service,
    result_mapper,
    solver_service,
)
from app.workers.celery_app import celery_app

logger = get_task_logger(__name__)


@contextmanager
def _session():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _fail(db, run: models.SolverRun, exc: Exception, started: float) -> Dict[str, Any]:
    logger.exception("run %s failed", run.id)
    solver_service.finish_run(
        db,
        run,
        models.RunStatus.FAILED,
        wall_seconds=time.time() - started,
        error=f"{type(exc).__name__}: {exc}",
    )
    return {"run_id": run.id, "status": "failed", "error": str(exc)}


# ---------------------------------------------------------------------------
# 1. instance processing
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.parse_instance", bind=True)
def parse_instance(self, instance_id: str) -> Dict[str, Any]:
    """Re-parse a stored instance and refresh its cardinalities and warnings.

    Import normally happens synchronously on upload; this task exists to
    re-validate an instance after the parser changes.
    """
    with _session() as db:
        row = db.get(models.Instance, instance_id)
        if row is None:
            return {"instance_id": instance_id, "status": "not_found"}
        inst, warnings = instance_adapter.parse_and_validate(row.raw_xml or "")
        summary = inst.summary()
        row.n_students = summary["students"]
        row.n_courses = summary["courses"]
        row.n_classes = summary["classes"]
        row.n_rooms = summary["rooms"]
        row.n_distributions = summary["distributions"]
        row.n_conflict_pairs = summary["conflict_pairs"]
        row.n_student_class_vars = summary["student_class_vars"]
        row.parse_warnings = warnings
        db.add(row)
        return {
            "instance_id": instance_id,
            "status": "ok",
            "warnings": warnings,
            "summary": summary,
        }


# ---------------------------------------------------------------------------
# 2. baseline solve
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.solve_variant", bind=True)
def solve_variant(
    self, run_id: str, time_limit: float = 60.0, workers: int = 2
) -> Dict[str, Any]:
    started = time.time()
    with _session() as db:
        run = db.get(models.SolverRun, run_id)
        if run is None:
            return {"run_id": run_id, "status": "not_found"}
        run.celery_task_id = self.request.id
        try:
            solver_service.set_progress(db, run, "loading_instance", 5)
            variant = db.get(models.InstanceVariant, run.variant_id)
            inst = solver_service.variant_instance(db, variant)

            solver_service.set_progress(db, run, "solving", 30)
            outcome = solver_service.solve_baseline(
                inst,
                granularity=(run.granularity or models.Granularity.COURSE).value
                if run.granularity != models.Granularity.TWO_LEVEL
                else "course",
                time_limit=time_limit,
                workers=workers,
            )

            variant.feasibility = outcome.feasibility
            db.add(variant)

            ev = outcome.evaluation
            solver_service.finish_run(
                db,
                run,
                outcome.status,
                wall_seconds=outcome.wall_seconds,
                objective_value=ev.objective_value if ev else None,
                optimality_gap=ev.optimality_gap if ev else None,
                model_variables=outcome.model_variables,
                model_constraints=outcome.model_constraints,
                n_relaxables=outcome.n_relaxables,
                extra=(
                    result_mapper.schedule_to_dict(ev, limit=200) if ev else None
                ),
            )
            return {
                "run_id": run_id,
                "status": outcome.status.value,
                "feasibility": outcome.feasibility.value,
                "objective": ev.objective_value if ev else None,
            }
        except Exception as exc:  # noqa: BLE001
            return _fail(db, run, exc, started)


# ---------------------------------------------------------------------------
# 3. infeasibility induction
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.induce_infeasibility", bind=True)
def induce_infeasibility(
    self,
    instance_id: str,
    method: str,
    parameter: float,
    seed: int = 0,
    time_limit: float = 60.0,
) -> Dict[str, Any]:
    """Create a variant with explicit parameters, then record its feasibility.

    Nothing is chosen automatically: the caller supplies the parameter and it is
    stored on the variant, so the variant is reproducible from its row alone.
    """
    with _session() as db:
        parent = db.get(models.Instance, instance_id)
        if parent is None:
            return {"instance_id": instance_id, "status": "not_found"}

        induction = models.InductionMethod(method)
        base = instance_adapter.load_solver_instance(parent)
        outcome = solver_service.induce(base, induction, parameter, seed)

        variant = models.InstanceVariant(
            instance_id=instance_id,
            label=outcome.label,
            induction_method=induction,
            induction_parameter=parameter,
            seed=seed,
            feasibility=models.FeasibilityStatus.UNKNOWN,
        )
        db.add(variant)
        db.flush()

        run = solver_service.create_run(
            db,
            variant.id,
            models.RunStage.SOLVE,
            granularity=models.Granularity.COURSE,
            time_limit=time_limit,
        )
        db.commit()

        started = time.time()
        try:
            solver_service.set_progress(db, run, "solving", 40)
            solve = solver_service.solve_baseline(
                outcome.instance, granularity="course", time_limit=time_limit
            )
            variant.feasibility = solve.feasibility
            db.add(variant)
            solver_service.finish_run(
                db,
                run,
                solve.status,
                wall_seconds=solve.wall_seconds,
                objective_value=(
                    solve.evaluation.objective_value if solve.evaluation else None
                ),
                model_variables=solve.model_variables,
                model_constraints=solve.model_constraints,
                n_relaxables=solve.n_relaxables,
            )
            return {
                "instance_id": instance_id,
                "variant_id": variant.id,
                "run_id": run.id,
                "method": method,
                "parameter": parameter,
                "seed": seed,
                "feasibility": solve.feasibility.value,
            }
        except Exception as exc:  # noqa: BLE001
            return _fail(db, run, exc, started)


# ---------------------------------------------------------------------------
# 4. diagnosis
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.diagnose", bind=True)
def diagnose(
    self,
    run_id: str,
    granularity: str = "two_level",
    method: str = "deletion",
    call_time_limit: float = 30.0,
    budget_seconds: float = 900.0,
    workers: int = 2,
) -> Dict[str, Any]:
    started = time.time()
    with _session() as db:
        run = db.get(models.SolverRun, run_id)
        if run is None:
            return {"run_id": run_id, "status": "not_found"}
        run.celery_task_id = self.request.id

        try:
            solver_service.set_progress(db, run, "loading_instance", 5)
            variant = db.get(models.InstanceVariant, run.variant_id)
            inst = solver_service.variant_instance(db, variant)

            stages = {"level_1_start": 15, "level_1_done": 50, "level_2_start": 55}

            def on_progress(stage: str, data: dict) -> None:
                pct = stages.get(stage, run.progress_percent or 10)
                solver_service.set_progress(db, run, f"diagnosis:{stage}", pct, data)

            solver_service.set_progress(db, run, "diagnosis", 10)
            outcome = diagnosis_service.run(
                inst,
                models.Granularity(granularity),
                method=method,
                call_time_limit=call_time_limit,
                budget_seconds=budget_seconds,
                workers=workers,
                progress=on_progress,
            )

            solver_service.set_progress(db, run, "persisting_conflicts", 90)
            conflicts = diagnosis_service.persist_conflicts(db, run, outcome)

            r = outcome.result
            stats = outcome.model.stats()
            solver_service.finish_run(
                db,
                run,
                outcome.status,
                wall_seconds=time.time() - started,
                solver_calls=r.total_solver_calls,
                level_1_seconds=r.level_1.seconds if r.level_1 else None,
                level_2_seconds=r.level_2.seconds if r.level_2 else None,
                level_1_mus_size=r.level_1.mus_size if r.level_1 else None,
                level_2_mus_size=r.level_2.mus_size if r.level_2 else None,
                implicated_courses=r.implicated_courses or None,
                model_variables=stats["variables"],
                model_constraints=stats["constraints"],
                n_relaxables=stats["relaxables"],
                extra=result_mapper.strategy_to_dict(r),
            )
            return {
                "run_id": run_id,
                "status": outcome.status.value,
                "diagnosis_status": r.status,
                "n_conflicts": len(conflicts),
                "level_1_mus_size": r.level_1.mus_size if r.level_1 else None,
                "level_2_mus_size": r.level_2.mus_size if r.level_2 else None,
                "implicated_courses": r.implicated_courses,
            }
        except Exception as exc:  # noqa: BLE001
            return _fail(db, run, exc, started)


# ---------------------------------------------------------------------------
# 5. repair generation
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.generate_repairs", bind=True)
def generate_repairs(
    self,
    run_id: str,
    granularity: str = "course",
    max_candidates: int = 3,
    budget_seconds: float = 600.0,
    call_time_limit: float = 30.0,
    workers: int = 2,
) -> Dict[str, Any]:
    started = time.time()
    with _session() as db:
        run = db.get(models.SolverRun, run_id)
        if run is None:
            return {"run_id": run_id, "status": "not_found"}
        run.celery_task_id = self.request.id

        try:
            solver_service.set_progress(db, run, "loading_instance", 5)
            variant = db.get(models.InstanceVariant, run.variant_id)
            inst = solver_service.variant_instance(db, variant)

            from equitab_solver.model import JointModel

            jm = JointModel(inst, demand_granularity=granularity)

            def on_progress(stage: str, data: dict) -> None:
                pct = {
                    "diagnosing": 25,
                    "hitting_set": 40,
                    "testing_repair": 55,
                    "repair_found": 75,
                }.get(stage, run.progress_percent or 20)
                solver_service.set_progress(db, run, f"repair:{stage}", pct, data)

            solver_service.set_progress(db, run, "generating_repairs", 15)
            outcome = repair_service.run(
                jm,
                max_candidates=max_candidates,
                budget_seconds=budget_seconds,
                call_time_limit=call_time_limit,
                workers=workers,
                progress=on_progress,
            )

            solver_service.set_progress(db, run, "evaluating_repair_cost", 85)
            rows = repair_service.persist_candidates(
                db, run, outcome, time_limit=call_time_limit, workers=workers
            )

            gen = outcome.generation
            solver_service.finish_run(
                db,
                run,
                outcome.status,
                wall_seconds=time.time() - started,
                solver_calls=gen.solver_calls,
                exhaustive=gen.exhaustive,
                stop_reason=gen.stop_reason,
                n_relaxables=jm.stats()["relaxables"],
                extra=result_mapper.generation_to_dict(gen),
            )
            return {
                "run_id": run_id,
                "status": outcome.status.value,
                "n_candidates": len(rows),
                "repair_ids": [r.id for r in rows],
                "exhaustive": gen.exhaustive,
                "stop_reason": gen.stop_reason,
            }
        except Exception as exc:  # noqa: BLE001
            return _fail(db, run, exc, started)


# ---------------------------------------------------------------------------
# 6. equity evaluation
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.evaluate_equity", bind=True)
def evaluate_equity(
    self,
    repair_id: str,
    lambdas: Optional[List[float]] = None,
    scheme: str = "decreasing",
    attribution_constants: Optional[Dict[str, float]] = None,
    granularity: str = "course",
    time_limit: float = 60.0,
    workers: int = 2,
) -> Dict[str, Any]:
    with _session() as db:
        repair = db.get(models.RepairCandidate, repair_id)
        if repair is None:
            return {"repair_id": repair_id, "status": "not_found"}

        parent_run = db.get(models.SolverRun, repair.run_id)
        run = solver_service.create_run(
            db,
            parent_run.variant_id,
            models.RunStage.EQUITY,
            granularity=models.Granularity(granularity),
            time_limit=time_limit,
            extra={"repair_id": repair_id},
        )
        run.celery_task_id = self.request.id
        db.commit()
        started = time.time()

        try:
            solver_service.set_progress(db, run, "loading_instance", 10)
            variant = db.get(models.InstanceVariant, parent_run.variant_id)
            inst = solver_service.variant_instance(db, variant)

            from equitab_solver.model import JointModel

            jm = JointModel(inst, demand_granularity=granularity)
            keys = [m.relaxable_key for m in repair.members]

            solver_service.set_progress(db, run, "calculating_incidence", 40)
            outcome = equity_service.compute_incidence(
                jm,
                keys,
                constants=attribution_constants,
                time_limit=time_limit,
                workers=workers,
            )
            equity_service.persist_incidence(db, repair, outcome)
            db.commit()

            solver_service.set_progress(db, run, "evaluating_equity", 75)
            evaluations = equity_service.evaluate_equity(
                db,
                repair,
                lambdas=tuple(lambdas) if lambdas else equity_service.DEFAULT_LAMBDAS,
                scheme=scheme,
                constants=attribution_constants,
            )

            solver_service.finish_run(
                db,
                run,
                models.RunStatus.SUCCEEDED,
                wall_seconds=time.time() - started,
                extra={
                    "repair_id": repair_id,
                    "n_students": len(outcome.vector.students),
                    "n_evaluations": len(evaluations),
                },
            )
            return {
                "repair_id": repair_id,
                "run_id": run.id,
                "status": "succeeded",
                "n_students": len(outcome.vector.students),
                "total_incidence": outcome.vector.total,
                "worst_incidence": outcome.vector.worst,
                "n_evaluations": len(evaluations),
            }
        except Exception as exc:  # noqa: BLE001
            return _fail(db, run, exc, started)


# ---------------------------------------------------------------------------
# Phase 3: experiments
# ---------------------------------------------------------------------------

@celery_app.task(name="equitab.run_experiment", bind=True)
def run_experiment(self, experiment_id: str) -> Dict[str, Any]:
    """Thin wrapper around experiment_service.execute.

    Deliberately thin: everything that decides anything lives in
    app/services/experiments, which in turn delegates to the experiments
    package. This task opens a session, records the Celery id, and calls it.

    A run that ends PARTIAL is not an error here: a cell that raised is a
    recorded result and the task returns normally so the records are kept. Only
    a failure of the run itself re-raises.
    """
    from app.services.experiments import experiment_service

    with _session() as db:
        experiment = db.get(models.Experiment, experiment_id)
        if experiment is None:
            return {"experiment_id": experiment_id, "status": "not_found"}
        experiment.celery_task_id = self.request.id
        db.commit()

        try:
            experiment = experiment_service.execute(db, experiment)
        except Exception as exc:
            logger.exception("experiment %s failed", experiment_id)
            # execute() has already written status=failed and the message
            return {
                "experiment_id": experiment_id,
                "status": models.ExperimentStatus.FAILED.value,
                "error": f"{type(exc).__name__}: {exc}",
            }

        return {
            "experiment_id": experiment_id,
            "status": experiment.status.value,
            "n_cells_done": experiment.n_cells_done,
            "n_cells_planned": experiment.n_cells_planned,
            "raw_path": experiment.raw_path,
            "commit_hash": experiment.commit_hash,
        }
