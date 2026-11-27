"""
Experiment orchestration.

Thirteen steps, in this order, for every cell of the experiment:

   1. load configuration            config.load / config.from_dict
   2. load or generate instance     instances.provision
   3. validate the instance         validate_parse, plus a baseline
                                    feasibility probe
   4. apply infeasibility induction instances.induce (inside provision)
   5. run the selected method       methods.run
   6. collect solver metrics        model size, statuses, wall time
   7. collect diagnosis metrics     per-level MUS size and runtime
   8. collect repair metrics        candidates, cardinality, minimality,
                                    stop reason, exhaustiveness
   9. collect equity metrics        incidence, OWA, tails, Gini
  10. record status                 completed / feasible / unrepaired /
                                    timeout / error -- all of them results
  11. persist the raw result        appended to results/raw/*.jsonl
  12. update the experiment summary results/summary/*.json and *.csv
  13. make the run reproducible     commit hash, environment, seeds,
                                    instance fingerprints and a verbatim copy
                                    of the configuration, all written beside
                                    the results

The runner computes no optimisation quantity itself. It provisions, calls,
measures and writes.

FAILURE IS A RESULT. A cell that raises is recorded with status 'error' and its
exception text, and the run continues. A cell that times out is recorded with
status 'timeout'. Nothing is silently dropped, because a results file missing
its hard cases is a misleading results file.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from equitab_solver.model import JointModel

from . import config as config_mod
from . import instances as instances_mod
from . import methods as methods_mod
from . import summarize as summarize_mod
from .record import (
    ExperimentRecord,
    STATUS_ERROR,
    STATUS_TIMEOUT,
    environment,
    selection_basis,
    utc_now,
)

Progress = Optional[Callable[[str, Dict[str, Any]], None]]


# ---------------------------------------------------------------------------
# reproducibility (step 13)
# ---------------------------------------------------------------------------

def repo_root(start: Optional[str] = None) -> str:
    here = start or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return here


def commit_hash(cwd: Optional[str] = None) -> Optional[str]:
    """The exact commit the measurement was taken at, or None.

    None is reported rather than a guess: a results file whose commit is
    unknown must say so.
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd or repo_root(),
            capture_output=True,
            text=True,
            timeout=15,
        )
        if out.returncode == 0:
            return out.stdout.strip() or None
    except Exception:
        pass
    return None


def working_tree_dirty(cwd: Optional[str] = None) -> Optional[bool]:
    """Whether TRACKED source differs from the recorded commit.

    Untracked files are deliberately excluded. A multi-slice batch writes its
    own results file into the tree while it runs, and that file is untracked
    until the batch is committed, so counting untracked paths made every
    benchmark record after the first claim that "the recorded commit does not
    fully describe the code that ran" when the code was in fact identical to
    the commit. Untracked paths are reported separately by
    `untracked_paths_present` and carry a weaker, accurate note.
    """
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=cwd or repo_root(),
            capture_output=True,
            text=True,
            timeout=15,
        )
        if out.returncode == 0:
            return bool(out.stdout.strip())
    except Exception:
        pass
    return None


def untracked_paths_present(cwd: Optional[str] = None) -> Optional[bool]:
    """Whether any untracked path exists. Not a statement about the code.

    Recorded because a configuration file that is not yet committed is a real
    provenance gap -- the configuration is not recoverable from the commit --
    even though the source that ran is exactly the commit.
    """
    try:
        out = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=cwd or repo_root(),
            capture_output=True,
            text=True,
            timeout=15,
        )
        if out.returncode == 0:
            return bool(out.stdout.strip())
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------

@dataclass
class RunArtifacts:
    experiment_id: str
    config_name: str
    raw_path: str
    log_path: str
    summary_json_path: str
    summary_csv_path: str
    config_copy_path: str
    records: List[ExperimentRecord] = field(default_factory=list)
    commit: Optional[str] = None
    dirty: Optional[bool] = None
    untracked: Optional[bool] = None
    started_at: str = ""
    finished_at: str = ""
    seconds: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "config_name": self.config_name,
            "commit": self.commit,
            "working_tree_dirty": self.dirty,
            "untracked_paths_present": self.untracked,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "seconds": self.seconds,
            "n_records": len(self.records),
            "raw_path": self.raw_path,
            "log_path": self.log_path,
            "summary_json_path": self.summary_json_path,
            "summary_csv_path": self.summary_csv_path,
            "config_copy_path": self.config_copy_path,
        }


class _Log:
    """Plain-text log, flushed per line so a killed run still has its history."""

    def __init__(self, path: str, echo: bool = False):
        self.path = path
        self.echo = echo
        self._fh = open(path, "a", encoding="utf-8")

    def write(self, text: str) -> None:
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        line = f"[{stamp}] {text}"
        self._fh.write(line + "\n")
        self._fh.flush()
        if self.echo:
            print(line, flush=True)

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass


def _slug(text: str) -> str:
    keep = [c if (c.isalnum() or c in "-_") else "-" for c in text]
    return "".join(keep).strip("-") or "experiment"


def _paths(
    out_root: str,
    config_name: str,
    experiment_id: str,
    stamp: Optional[str] = None,
) -> Dict[str, str]:
    """Where this run writes.

    `stamp` is accepted so a long experiment can be executed in several
    invocations that append to ONE results file. The file is never truncated,
    so a chunked run and a single run produce the same artefact.
    """
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = f"{stamp}__{_slug(config_name)}__{experiment_id}"
    for sub in ("raw", "summary", "logs"):
        os.makedirs(os.path.join(out_root, sub), exist_ok=True)
    return {
        "raw": os.path.join(out_root, "raw", base + ".jsonl"),
        "log": os.path.join(out_root, "logs", base + ".log"),
        "summary_json": os.path.join(out_root, "summary", base + ".json"),
        "summary_csv": os.path.join(out_root, "summary", base + ".csv"),
        "config_copy": os.path.join(out_root, "summary", base + ".config.json"),
    }


# ---------------------------------------------------------------------------
# frozen Phase 4A scope statement
# ---------------------------------------------------------------------------
#
# Written onto every record so that no figure can be read as unrestricted
# ITC-2019 feasibility. The wording is identical here, in the protocol document
# and in the paper.

MODELED_SUBSET = "ITC-2019 instances under the EQUITAB modeled constraint subset"

UNSUPPORTED_FEATURES = (
    "itc_distribution_constraints",
    "room_travel_times",
    "weight_distribution",
    "weight_student",
)

BENCHMARK_ITC2019 = "itc2019"
POPULATION_ALL = "all_instance_timetabling"
POPULATION_STUDENT = "student_equity"
POPULATION_ZERO_STUDENT = "zero_student_timetable_only"

#: The eight official instances that legitimately carry no <student> elements.
#: They stay in the benchmark; their per-student equity metrics are recorded as
#: not applicable rather than as zero.
ZERO_STUDENT_INSTANCES = frozenset({
    "bet-sum18", "iku-fal17", "iku-spr18", "lums-fal17",
    "lums-spr18", "lums-sum17", "tg-fal17", "tg-spr18",
})


def benchmark_population(is_benchmark, n_students):
    """Which frozen population a row belongs to."""
    if not is_benchmark:
        return None
    if n_students:
        return POPULATION_STUDENT
    return POPULATION_ZERO_STUDENT


# ---------------------------------------------------------------------------
# step 3: validation
# ---------------------------------------------------------------------------

def probe_feasibility(
    pi: instances_mod.ProvisionedInstance,
    time_limit: float,
    workers: int,
    overlap_encoding: str = "pairwise",
) -> Tuple[str, float]:
    """Solve the provisioned instance with every relaxable asserted.

    This is what makes the induction auditable: if the answer is not
    INFEASIBLE, the perturbation did not do what the configuration intended,
    and every downstream record for this instance says so.
    """
    jm = JointModel(
        pi.instance,
        demand_granularity="course",
        overlap_encoding=overlap_encoding,
    )
    started = time.time()
    status, _solver, _core = jm.solve(time_limit=time_limit, workers=workers)
    return status, time.time() - started


# ---------------------------------------------------------------------------
# steps 6-10: outcome -> record
# ---------------------------------------------------------------------------

def _fill_from_outcome(
    rec: ExperimentRecord, outcome: methods_mod.MethodOutcome
) -> None:
    rec.status = outcome.status
    rec.feasibility_status = outcome.feasibility_status
    rec.truncated = rec.truncated or outcome.truncated
    for n in outcome.notes:
        rec.note(n)

    # step 6: solver metrics
    if outcome.model_stats:
        rec.model_variables = outcome.model_stats.get("variables")
        rec.model_constraints = outcome.model_stats.get("constraints")
        rec.n_relaxables = outcome.model_stats.get("relaxables")
        # Phase 4A scalability block. Present for every encoding; the hybrid
        # pair split is 0/0/0 under a uniform encoding rather than absent, so a
        # column never has to be guessed at read time.
        stats = outcome.model_stats
        rec.overlap_constraints = stats.get("overlap_constraints_total")
        rec.arith_pair_aux_vars = stats.get("arith_pair_aux_vars")
        rec.hybrid_pairwise_pairs = stats.get("hybrid_pairwise_pairs")
        rec.hybrid_arithmetic_pairs = stats.get("hybrid_arithmetic_pairs")
        rec.hybrid_skipped_pairs = stats.get("hybrid_skipped_pairs")

    # step 7: diagnosis metrics
    rec.diagnosis_seconds = outcome.diagnosis_seconds
    diag = outcome.diagnosis
    if diag is not None:
        rec.diagnosis_status = diag.status
        rec.diagnosis_solver_calls = diag.total_solver_calls
        rec.implicated_courses = list(diag.implicated_courses) or None
        rec.diagnosis_level2_reached = diag.level_2 is not None
        if diag.level_1 is not None:
            rec.core_size = diag.level_1.core_size
        if diag.level_2 is not None:
            rec.core_size = diag.level_2.core_size
        if diag.level_1 is not None:
            rec.level_1_mus_size = diag.level_1.mus_size
            rec.level_1_seconds = diag.level_1.seconds
        if diag.level_2 is not None:
            rec.level_2_mus_size = diag.level_2.mus_size
            rec.level_2_seconds = diag.level_2.seconds

    # step 8: repair metrics
    gen = outcome.generation
    if gen is not None:
        rec.n_candidates = len(gen.candidates)
        rec.repair_exhaustive = gen.exhaustive
        rec.repair_stop_reason = gen.stop_reason
        rec.repair_solver_calls = gen.solver_calls
        rec.repair_seconds = gen.seconds
    rec.selected_keys = outcome.selected_keys
    rec.selected_cardinality = outcome.selected_cardinality
    rec.selected_families = outcome.selected_families
    rec.repair_verified_feasible = outcome.verified_feasible
    rec.repair_verified_minimal = outcome.verified_minimal
    if gen is not None and gen.candidates:
        rec.candidate_cardinalities = sorted(
            c.cardinality for c in gen.candidates
        )
    # What may honestly be said about the selection. Derived from the
    # enumeration outcome, never asserted by a method: a truncated or
    # non-exhaustive enumeration cannot produce an optimality claim.
    rec.selection_basis = selection_basis(
        n_candidates=rec.n_candidates,
        exhaustive=rec.repair_exhaustive,
        truncated=bool(rec.truncated),
        selected=bool(outcome.selected_keys),
    )
    rec.timed_out = rec.status == STATUS_TIMEOUT

    # step 9: efficiency and equity metrics
    ev = outcome.evaluation
    if ev is not None:
        rec.solution_status = ev.status
        rec.objective_value = ev.objective_value
        rec.optimality_gap = ev.optimality_gap
        rec.efficiency_value = ev.efficiency.total
        rec.relaxation_magnitudes = ev.relaxation.as_dict()
    inc = outcome.incidence
    if inc is not None:
        rec.total_incidence = inc.total
        rec.worst_incidence = inc.worst
        rec.affected_students = inc.affected_count
        rec.mean_incidence = (
            inc.total / len(inc.students) if inc.students else None
        )
        rec.theta_1 = inc.worst
        # A digest of the full gamma vector. OWA and Gini are reproducible from
        # the vector, not from the aggregates, so a row carries proof of which
        # vector it was computed over without carrying the vector itself.
        if inc.students:
            import hashlib

            payload = ";".join(
                f"{s.student_id}={s.burden!r}" for s in inc.students
            )
            rec.incidence_vector_sha256 = hashlib.sha256(
                payload.encode("utf-8")
            ).hexdigest()
    eq = outcome.equity
    if eq is not None:
        rec.owa_value = eq.owa_value
        rec.combined_value = eq.combined_value
        rec.gini = eq.gini_value
        rec.tail_levels = dict(eq.tail_levels) if eq.tail_levels else None
        rec.worst_incidence = eq.worst_case_incidence
        rec.total_incidence = eq.total_incidence
        rec.mean_incidence = eq.mean_incidence
        rec.theta_1 = eq.worst_case_incidence
    if rec.equity_applicable is False:
        # A zero-student instance has no student to bear a burden. Leaving a
        # zero here would be read as "a repair that hurt nobody", which is a
        # different claim from "there is nobody to hurt".
        rec.total_incidence = None
        rec.worst_incidence = None
        rec.mean_incidence = None
        rec.theta_1 = None
        rec.gini = None
        rec.owa_value = None
        rec.affected_students = None
        rec.incidence_vector_sha256 = None


# ---------------------------------------------------------------------------
# PoER lives in summarize: it is a function of several records, not of one.
# It is applied here too so a single-invocation run has it on the records
# themselves, and again at summary time over the whole results file.
# ---------------------------------------------------------------------------

attach_poer = summarize_mod.attach_poer


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

def run_experiment(
    cfg: config_mod.ExperimentConfig,
    out_root: str = "results",
    base_dir: Optional[str] = None,
    progress: Progress = None,
    echo: bool = False,
    experiment_id: Optional[str] = None,
    stamp: Optional[str] = None,
    from_cell: int = 0,
    to_cell: Optional[int] = None,
) -> RunArtifacts:
    cfg.validate()                                     # step 1
    experiment_id = experiment_id or uuid.uuid4().hex[:12]
    paths = _paths(out_root, cfg.name, experiment_id, stamp=stamp)
    log = _Log(paths["log"], echo=echo)
    env = environment()
    art = RunArtifacts(
        experiment_id=experiment_id,
        config_name=cfg.name,
        raw_path=paths["raw"],
        log_path=paths["log"],
        summary_json_path=paths["summary_json"],
        summary_csv_path=paths["summary_csv"],
        config_copy_path=paths["config_copy"],
        commit=commit_hash(base_dir),
        dirty=working_tree_dirty(base_dir),
        untracked=untracked_paths_present(base_dir),
        started_at=utc_now(),
    )
    t0 = time.time()

    def emit(stage: str, data: Dict[str, Any]) -> None:
        if progress:
            progress(stage, data)

    log.write(f"experiment {experiment_id} config={cfg.name!r}")
    log.write(
        f"commit={art.commit} tracked_dirty={art.dirty} "
        f"untracked_present={art.untracked}"
    )
    log.write(f"environment={json.dumps(env, sort_keys=True)}")
    if art.dirty:
        log.write(
            "WARNING working tree has uncommitted changes: this result cannot "
            "be reproduced from the recorded commit alone"
        )

    # step 13: the configuration actually used, verbatim, beside the results
    with open(paths["config_copy"], "w", encoding="utf-8") as fh:
        json.dump(
            {
                "experiment_id": experiment_id,
                "commit": art.commit,
                "working_tree_dirty": art.dirty,
                "environment": env,
                "config": cfg.as_dict(),
            },
            fh,
            indent=2,
            sort_keys=True,
            default=str,
        )

    all_cells = cfg.cells()
    lo = max(0, from_cell)
    hi = len(all_cells) if to_cell is None else min(len(all_cells), to_cell)
    cells = all_cells[lo:hi]
    if (lo, hi) != (0, len(all_cells)):
        log.write(
            f"{len(all_cells)} cells planned; running slice [{lo}:{hi}] in this "
            f"invocation and appending to the same results file"
        )
    else:
        log.write(f"{len(cells)} cells planned")
    emit(
        "planned",
        {
            "cells": len(cells),
            "cells_total": len(all_cells),
            "slice": [lo, hi],
            "experiment_id": experiment_id,
        },
    )

    provisioned: Dict[str, instances_mod.ProvisionedInstance] = {}
    probes: Dict[str, Tuple[str, float]] = {}

    # Step 11 happens PER CELL, not at the end. A long sweep that is killed
    # part-way must keep the cells it already measured: those measurements are
    # results, and losing them would quietly bias a results file towards the
    # cheap cases.
    raw_fh = open(paths["raw"], "a", encoding="utf-8")

    for idx, cell in enumerate(cells):
        spec: config_mod.InstanceSpec = cell["instance"]
        method: str = cell["method"]
        gran: str = cell["granularity"]
        lam: Optional[float] = cell["lambda_value"]
        rep: int = cell["run_index"]
        cell_number = lo + idx
        tag = f"{spec.label}/{method}/{gran}/lambda={lam}/rep={rep}"

        rec = ExperimentRecord(
            record_id=uuid.uuid4().hex[:12],
            experiment_id=experiment_id,
            config_name=cfg.name,
            method=method,
            run_index=rep,
            diagnosis_granularity=gran,
            diagnosis_method=cfg.diagnosis_method,
            lambda_value=lam,
            owa_scheme=cfg.owa_scheme,
            owa_weights_label=(
                cfg.owa_scheme
                if cfg.owa_scheme != "custom"
                else f"custom({len(cfg.custom_weights or [])})"
            ),
            attribution_constants=dict(cfg.attribution_constants),
            elastic_weights=dict(cfg.elastic_weights),
            call_time_limit_seconds=cfg.budgets.call_time_limit_seconds,
            budget_seconds=cfg.budgets.repair_budget_seconds,
            max_candidates=cfg.budgets.max_candidates,
            workers=cfg.workers,
            seed=cfg.seed,
            ablation=cfg.ablation,
            overlap_encoding=cfg.overlap_encoding,
            solve_time_limit_seconds=cfg.budgets.solve_time_limit_seconds,
            construction_time_limit_seconds=(
                cfg.budgets.construction_time_limit_seconds
            ),
            diagnosis_budget_seconds=cfg.budgets.diagnosis_budget_seconds,
            duplicate_patience=cfg.budgets.duplicate_patience,
            repeats=cfg.repeats,
            memory_limit_mb=cfg.budgets.memory_limit_mb,
            pythonhashseed=os.environ.get("PYTHONHASHSEED"),
            modeled_subset=MODELED_SUBSET,
            unsupported_features=list(UNSUPPORTED_FEATURES),
            solver_version=env.get("ortools_version"),
            commit_hash=art.commit,
            env=env,
            started_at=utc_now(),
        )
        if cfg.ablation != config_mod.ABLATION_NONE:
            rec.note(f"ablation: {config_mod.ABLATION_LABEL[cfg.ablation]}")
        if art.dirty:
            rec.note(
                "measured with uncommitted changes to TRACKED files; the "
                "recorded commit does not fully describe the code that ran"
            )
        elif art.untracked:
            rec.note(
                "the tracked source matched the recorded commit exactly, but "
                "untracked paths were present (a results file being written, "
                "or a configuration not yet committed), so the configuration "
                "may not be recoverable from the commit alone"
            )

        cell_start = time.time()
        log.write(f"cell {cell_number + 1}/{len(all_cells)} {tag}")
        emit(
            "cell_start",
            {"index": cell_number, "total": len(all_cells), "tag": tag},
        )

        try:
            # steps 2 and 4
            if spec.label not in provisioned:
                provisioned[spec.label] = instances_mod.provision(spec, base_dir=base_dir)
                log.write(
                    f"  provisioned {spec.label}: "
                    f"{json.dumps(provisioned[spec.label].summary, sort_keys=True)} "
                    f"induction={provisioned[spec.label].induction_description}"
                )
            pi = provisioned[spec.label]

            rec.instance_name = pi.instance.name
            rec.instance_source = pi.source
            rec.instance_is_benchmark = pi.is_benchmark
            rec.instance_fingerprint = pi.fingerprint
            rec.generator_config = pi.generator_config
            rec.induction_method = pi.induction_method
            rec.induction_parameter = pi.induction_parameter
            rec.induction_seed = pi.induction_seed
            if pi.induction_method == "capacity_tighten":
                rec.induction_beta = pi.induction_parameter
            rec.parse_warnings = list(pi.parse_warnings) or None
            rec.n_students = pi.summary.get("students")
            rec.n_courses = pi.summary.get("courses")
            rec.n_classes = pi.summary.get("classes")
            rec.n_rooms = pi.summary.get("rooms")
            rec.n_conflict_pairs = pi.summary.get("conflict_pairs")
            rec.n_distributions = pi.summary.get("distributions")
            if pi.is_benchmark:
                rec.benchmark = BENCHMARK_ITC2019
                rec.instance_file = os.path.basename(pi.path) if pi.path else None
            rec.benchmark_population = benchmark_population(
                pi.is_benchmark, rec.n_students
            )
            # Zero-student instances stay in the benchmark. Their per-student
            # equity metrics are NOT APPLICABLE, which is not the same as zero.
            rec.equity_applicable = bool(rec.n_students)
            if not rec.equity_applicable:
                rec.note(
                    "this instance carries no students, so every per-student "
                    "equity metric is NOT APPLICABLE rather than zero"
                )
            if pi.is_benchmark:
                rec.note(
                    "measured under the EQUITAB modeled constraint subset; "
                    "ITC-2019 distribution constraints and room travel times "
                    "are not enforced, so this is not unrestricted ITC-2019 "
                    "feasibility"
                )
            for n in pi.notes:
                rec.note(n)
            if pi.parse_warnings:
                rec.note(
                    f"validate_parse reported {len(pi.parse_warnings)} warning(s) "
                    f"for this instance"
                )

            # step 3
            if spec.label not in probes:
                probes[spec.label] = probe_feasibility(
                    pi,
                    cfg.budgets.solve_time_limit_seconds,
                    cfg.workers,
                    overlap_encoding=cfg.overlap_encoding,
                )
                log.write(
                    f"  baseline feasibility probe: {probes[spec.label][0]} in "
                    f"{probes[spec.label][1]:.2f}s"
                )
            probe_status, probe_seconds = probes[spec.label]
            rec.note(f"baseline feasibility probe returned {probe_status}")
            # The probe runs on the PROVISIONED instance, i.e. after any
            # induction. Which of the two status fields it fills therefore
            # depends on whether an induction was applied; the other stays
            # null rather than being guessed at.
            if spec.induction_method == "none":
                rec.pre_induction_status = probe_status
            else:
                rec.post_induction_status = probe_status
                rec.note(
                    f"this row measures an ITC-2019 instance under the EQUITAB "
                    f"modeled constraint subset with "
                    f"{spec.induction_method} induction "
                    f"beta={spec.induction_parameter}; the induction is an "
                    f"experimental device for creating controlled "
                    f"infeasibility and is not a property of the original "
                    f"ITC-2019 instance"
                )
            if probe_status in ("OPTIMAL", "FEASIBLE") and spec.induction_method != "none":
                rec.note(
                    f"the induction ({spec.induction_method} at "
                    f"{spec.induction_parameter}) did NOT make this instance "
                    f"infeasible; there is nothing to diagnose and any "
                    f"diagnosis figure below is absent for that reason"
                )
            if probe_status == "UNKNOWN":
                rec.truncated = True
                rec.note(
                    f"the baseline probe did not settle feasibility within "
                    f"{cfg.budgets.solve_time_limit_seconds}s, so 'infeasible' "
                    f"is not established for this instance"
                )

            # step 5
            lam_effective = 0.0 if cfg.ablation == config_mod.ABLATION_A1_LAMBDA_ZERO else lam
            ctx = methods_mod.MethodContext(
                instance=pi.instance,
                method=method,
                granularity=gran,
                diagnosis_method=cfg.diagnosis_method,
                lambda_value=lam_effective,
                owa_scheme=cfg.owa_scheme,
                custom_weights=cfg.custom_weights,
                attribution_constants=dict(cfg.attribution_constants),
                elastic_weights=dict(cfg.elastic_weights),
                budgets=cfg.budgets,
                workers=cfg.workers,
                ablation=cfg.ablation,
                overlap_encoding=cfg.overlap_encoding,
                progress=progress,
            )
            outcome = methods_mod.run(ctx)
            _fill_from_outcome(rec, outcome)           # steps 6-10
            if outcome.extra:
                rec.note(
                    "method detail: "
                    + json.dumps(
                        {
                            k: v
                            for k, v in outcome.extra.items()
                            if k != "candidate_scores"
                        },
                        sort_keys=True,
                        default=str,
                    )
                )

        except Exception as exc:                        # step 10
            rec.status = STATUS_ERROR
            rec.error_message = f"{type(exc).__name__}: {exc}"
            rec.note("this cell raised; the run continued and the failure is recorded")
            log.write(f"  ERROR {rec.error_message}")
            log.write("  " + traceback.format_exc().replace("\n", "\n  "))

        rec.finished_at = utc_now()
        rec.wall_seconds = time.time() - cell_start
        art.records.append(rec)
        raw_fh.write(rec.to_json() + "\n")          # step 11, per cell
        raw_fh.flush()
        os.fsync(raw_fh.fileno())
        log.write(
            f"  -> status={rec.status} cardinality={rec.selected_cardinality} "
            f"efficiency={rec.efficiency_value} owa={rec.owa_value} "
            f"truncated={rec.truncated} wall={rec.wall_seconds:.2f}s"
        )
        emit(
            "cell_done",
            {
                "index": cell_number,
                "total": len(all_cells),
                "tag": tag,
                "status": rec.status,
                "wall_seconds": rec.wall_seconds,
            },
        )

    raw_fh.close()
    attach_poer(art.records)

    # step 12 -- the summary is derived from the RESULTS FILE, not from this
    # invocation's records, so a chunked run summarises everything written so
    # far rather than only the latest slice.
    art.finished_at = utc_now()
    art.seconds = time.time() - t0
    from .record import read_jsonl as _read_jsonl

    try:
        all_records = _read_jsonl(paths["raw"])
    except Exception:
        all_records = art.records
    summarize_mod.attach_poer(all_records)
    summary = summarize_mod.summarise(all_records, run=art.as_dict())
    with open(paths["summary_json"], "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, sort_keys=True, default=str)
    summarize_mod.write_csv(all_records, paths["summary_csv"])

    log.write(
        f"done: {len(art.records)} records in {art.seconds:.1f}s -> {paths['raw']}"
    )
    log.close()
    emit("finished", art.as_dict())
    return art
