"""
The five experimental methods.

Every one of them calls equitab_solver. None of them restates its mathematics.
Where a method needs something the solver package does not offer -- a weighted
elastic objective, a pinned timetable -- it is built by adding to the model
JointModel already produced, never by rebuilding the formulation.

WHAT EACH METHOD IS, AND WHAT IT IS NOT
---------------------------------------
B1  weighted elastic repair. The whole relaxable family is left free and a
    weighted count of dropped constraints is minimised. This is the standard
    elastic-programming answer to infeasibility. It returns a minimum-WEIGHT
    relaxation, which is not the same thing as a minimal correction set: it may
    be non-minimal under set inclusion, and whether it is, is measured here
    rather than assumed.

B2  solver-default relaxation. CP-SAT has NO native feasibility-repair utility
    -- there is no equivalent of Gurobi's feasRelax or MOSEK's
    primal-feasibility repair. So "solver default" cannot mean "call the
    solver's repair routine", because none exists. What it means here, stated
    plainly, is: assert nothing, impose no preference over which constraints
    are dropped, and report what the solver happened to drop. It is a
    lower-bound-of-effort reference point. It is NOT an MCS method, it claims
    no minimality, and its result depends on search order.

B3  minimum-cardinality MCS. Diagnose, enumerate correction sets, take the
    smallest. No equity term. When enumeration is truncated by a budget, the
    result is the smallest OBSERVED correction set, and `truncated` says so;
    it is not the minimum-cardinality correction set.

B4  two-stage timetabling then sectioning. Genuinely sequential: stage A
    solves a timetable with the student body removed from the model entirely,
    stage B pins that timetable and only then considers sectioning. It does not
    quietly solve the joint problem and report it as sequential. This is the
    baseline the joint formulation is argued against.

Proposed  EQUITAB. Diagnose (two-level by default), enumerate correction sets,
    attribute per-student repair incidence, evaluate the OWA equity operator at
    the configured lambda, and select by the combined objective.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from equitab_solver import equity as equity_mod
from equitab_solver import incidence as incidence_mod
from equitab_solver import mcs as mcs_mod
from equitab_solver import solution as solution_mod
from equitab_solver import strategies
from equitab_solver.instance import Instance
from equitab_solver.model import ALL_FAMILIES, JointModel
from equitab_solver.mus import Diagnoser

from . import config as config_mod
from .record import (
    METHOD_B1,
    METHOD_B2,
    METHOD_B3,
    METHOD_B4,
    METHOD_PROPOSED,
    STATUS_COMPLETED,
    STATUS_FEASIBLE_NO_REPAIR,
    STATUS_INFEASIBLE_UNREPAIRED,
    STATUS_TIMEOUT,
)

Progress = Optional[Callable[[str, Dict[str, Any]], None]]


@dataclass
class MethodContext:
    """Everything a method is allowed to know. No hidden defaults."""

    instance: Instance
    method: str
    granularity: str
    diagnosis_method: str
    lambda_value: Optional[float]
    owa_scheme: str
    custom_weights: Optional[List[float]]
    attribution_constants: Dict[str, float]
    elastic_weights: Dict[str, float]
    budgets: config_mod.Budgets
    workers: int
    ablation: str = config_mod.ABLATION_NONE
    # The exact overlap encoding every JointModel in this method is built with.
    # Falls back to the solver's own default so a hand-built context behaves
    # exactly as before; the runner always passes the configured value, which
    # is "hybrid" for a frozen Phase 4A experiment.
    overlap_encoding: str = "pairwise"
    progress: Progress = None

    def emit(self, stage: str, **data: Any) -> None:
        if self.progress:
            self.progress(stage, data)

    def constants(self) -> incidence_mod.AttributionConstants:
        return incidence_mod.AttributionConstants(**self.attribution_constants)


@dataclass
class MethodOutcome:
    """The measurement. Anything not measured stays None."""

    status: str
    feasibility_status: Optional[str] = None
    truncated: bool = False
    notes: List[str] = field(default_factory=list)

    model_stats: Optional[Dict[str, int]] = None
    diagnosis: Optional[strategies.StrategyResult] = None
    diagnosis_seconds: Optional[float] = None
    generation: Optional[mcs_mod.GenerationResult] = None

    selected_keys: Optional[List[str]] = None
    selected_cardinality: Optional[int] = None
    selected_families: Optional[Dict[str, int]] = None
    verified_feasible: Optional[bool] = None
    verified_minimal: Optional[bool] = None

    evaluation: Optional[solution_mod.SolutionEvaluation] = None
    incidence: Optional[incidence_mod.IncidenceVector] = None
    equity: Optional[equity_mod.EquityEvaluation] = None

    extra: Dict[str, Any] = field(default_factory=dict)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------

def _model_granularity(ctx: MethodContext) -> str:
    """The demand granularity a JointModel should be built at.

    'two_level' is a diagnosis strategy, not a model granularity: its first
    pass is a course-granularity model. A method that builds its own model
    therefore starts coarse.
    """
    return "student" if ctx.granularity == "student" else "course"


def _families_of(jm: JointModel, keys: List[str]) -> Dict[str, int]:
    out: Dict[str, int] = {f: 0 for f in ALL_FAMILIES}
    for k in keys:
        rel = jm.relaxables.get(k)
        if rel is not None:
            out[rel.family] = out.get(rel.family, 0) + 1
    return {k: v for k, v in out.items() if v}


def _measure_repair(
    ctx: MethodContext,
    jm: JointModel,
    out: MethodOutcome,
    relaxed_keys: List[str],
) -> None:
    """Solve under a repair and record efficiency, incidence and equity.

    Used by every method, so the comparison columns are produced identically
    regardless of how the repair was chosen. For the baselines these equity
    figures are MEASURED on their solution; none of them optimises for equity.
    """
    evaluation, _core = solution_mod.solve_and_evaluate(
        jm,
        relaxed_keys=relaxed_keys,
        time_limit=ctx.budgets.solve_time_limit_seconds,
        workers=ctx.workers,
    )
    out.evaluation = evaluation
    if evaluation.status not in ("OPTIMAL", "FEASIBLE"):
        out.note(
            f"the repaired model did not solve within "
            f"{ctx.budgets.solve_time_limit_seconds}s (status {evaluation.status}), "
            f"so no efficiency, incidence or equity figure exists for it"
        )
        return

    if not jm.inst.students:
        # A zero-student official instance. There is no student to bear a
        # burden, so gamma is an empty vector and the equity operator has
        # nothing to aggregate. Recording that as NOT APPLICABLE is the frozen
        # protocol; computing it would mean inventing a population, and raising
        # would mean excluding a legitimate benchmark instance.
        out.note(
            "this instance carries no students, so repair incidence and every "
            "equity metric are NOT APPLICABLE rather than zero; efficiency and "
            "the repair itself are recorded normally"
        )
        return

    inc = incidence_mod.compute(jm, evaluation, constants=ctx.constants())
    out.incidence = inc

    lam = 0.0 if ctx.lambda_value is None else float(ctx.lambda_value)
    out.equity = equity_mod.evaluate(
        inc.values,
        efficiency=evaluation.efficiency.total,
        lambda_value=lam,
        scheme=equity_mod.WeightScheme(ctx.owa_scheme),
        custom_weights=ctx.custom_weights,
    )


def _diagnose(
    ctx: MethodContext, out: MethodOutcome
) -> Tuple[Optional[strategies.StrategyResult], Optional[JointModel], Optional[List[str]]]:
    """Run the configured diagnosis, honouring ablation A2.

    Returns (strategy_result, model, seed_conflict). `seed_conflict` is the
    conflict that repair enumeration should start from -- the MUS normally, the
    raw solver core under A2.
    """
    started = time.time()

    if ctx.ablation == config_mod.ABLATION_A2_RAW_CORE:
        # A2 removes MUS minimisation: repair enumeration is seeded with the
        # raw core CP-SAT returns, unminimised.
        jm = JointModel(
            ctx.instance,
            demand_granularity=_model_granularity(ctx),
            overlap_encoding=ctx.overlap_encoding,
        )
        status, _solver, core = jm.solve(
            time_limit=ctx.budgets.call_time_limit_seconds, workers=ctx.workers
        )
        out.diagnosis_seconds = time.time() - started
        out.model_stats = jm.stats()
        if status != "INFEASIBLE":
            out.feasibility_status = "feasible" if status in ("OPTIMAL", "FEASIBLE") else "unknown"
            return None, jm, None
        out.feasibility_status = "infeasible"
        out.note(
            "ablation A2: repair enumeration seeded with the raw solver core, "
            "which is not minimal under set inclusion"
        )
        out.extra["raw_core_size"] = len(core)
        return None, jm, list(core)

    result, jm = strategies.diagnose(
        ctx.instance,
        strategy=strategies.Granularity(ctx.granularity),
        method=ctx.diagnosis_method,
        call_time_limit=ctx.budgets.call_time_limit_seconds,
        budget_seconds=ctx.budgets.diagnosis_budget_seconds,
        workers=ctx.workers,
        overlap_encoding=ctx.overlap_encoding,
        progress=ctx.progress,
    )
    out.diagnosis = result
    out.diagnosis_seconds = time.time() - started
    out.model_stats = jm.stats()

    if result.status == "FEASIBLE":
        out.feasibility_status = "feasible"
        return result, jm, None
    if result.status in ("TIMEOUT", "UNKNOWN"):
        out.feasibility_status = "unknown"
        out.truncated = True
        out.note(
            f"diagnosis ended with status {result.status} after "
            f"{result.total_seconds:.1f}s; no conflict was isolated. A timeout "
            f"is a result and is recorded as one."
        )
        return result, jm, None

    out.feasibility_status = "infeasible"
    final = result.final
    return result, jm, list(final.mus_keys) if final else None


def _generate_repairs(
    ctx: MethodContext,
    jm: JointModel,
    out: MethodOutcome,
    seed_conflict: Optional[List[str]],
) -> Optional[mcs_mod.GenerationResult]:
    gen = mcs_mod.generate(
        jm,
        max_candidates=ctx.budgets.max_candidates,
        budget_seconds=ctx.budgets.repair_budget_seconds,
        call_time_limit=ctx.budgets.call_time_limit_seconds,
        workers=ctx.workers,
        seed_conflicts=[seed_conflict] if seed_conflict else None,
        verify=True,
        duplicate_patience=ctx.budgets.duplicate_patience,
        progress=ctx.progress,
    )
    out.generation = gen
    if not gen.exhaustive:
        out.truncated = True
        out.note(
            f"correction-set enumeration stopped on '{gen.stop_reason}' rather "
            f"than exhausting the hitting sets, so the candidate set is a "
            f"subset of the minimal correction sets and the smallest "
            f"cardinality seen is an observed minimum, not the minimum"
        )
    return gen


def _record_selection(
    out: MethodOutcome, jm: JointModel, cand: mcs_mod.RepairCandidate
) -> None:
    out.selected_keys = list(cand.keys)
    out.selected_cardinality = cand.cardinality
    out.selected_families = _families_of(jm, list(cand.keys))
    out.verified_feasible = cand.feasible
    out.verified_minimal = cand.is_minimal


# ---------------------------------------------------------------------------
# B1 weighted elastic repair
# ---------------------------------------------------------------------------

def run_b1(ctx: MethodContext) -> MethodOutcome:
    out = MethodOutcome(status=STATUS_COMPLETED)
    out.note(
        "B1 minimises a weighted count of dropped constraints. The weights are "
        "a modelling choice recorded with the result, not a property of the "
        "instance. A minimum-weight relaxation need not be minimal under set "
        "inclusion; minimality is verified below rather than assumed."
    )
    if ctx.lambda_value not in (None, 0.0):
        out.note("B1 has no equity term; lambda does not enter its objective")

    ctx.emit("b1_build", granularity=_model_granularity(ctx))
    jm = JointModel(
        ctx.instance,
        demand_granularity=_model_granularity(ctx),
        overlap_encoding=ctx.overlap_encoding,
    )
    out.model_stats = jm.stats()

    weights: Dict[str, int] = {}
    for fam in ALL_FAMILIES:
        w = ctx.elastic_weights.get(fam)
        if w is None:
            raise ValueError(
                f"B1 requires an elastic weight for family {fam!r}; nothing is "
                f"defaulted silently"
            )
        weights[fam] = int(round(float(w)))
        if weights[fam] != float(w):
            out.note(
                f"elastic weight for {fam} rounded from {w} to {weights[fam]}: "
                f"CP-SAT objective coefficients are integral"
            )

    model = jm.m.Clone()
    model.ClearAssumptions()
    terms = []
    for key, rel in jm.relaxables.items():
        lit = jm.assumption[key]
        terms.append(weights[rel.family] * (1 - lit))
    if not terms:
        out.status = STATUS_FEASIBLE_NO_REPAIR
        out.note("the model has no relaxable constraints, so there is nothing to relax")
        return out
    # Replaces the efficiency objective. B1 therefore optimises the relaxation
    # cost alone; the efficiency figure reported for it is measured on the
    # resulting solution, not optimised. Stating this is cheaper than inventing
    # an exchange rate between a dropped constraint and a soft penalty.
    model.Minimize(sum(terms))
    out.note(
        "B1's objective is the weighted relaxation cost alone; its reported "
        "efficiency is measured on the resulting solution, not optimised, "
        "because the instance format declares no exchange rate between a "
        "dropped constraint and a soft penalty"
    )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = ctx.budgets.solve_time_limit_seconds
    solver.parameters.num_search_workers = ctx.workers
    started = time.time()
    status = solver.Solve(model)
    name = solver.StatusName(status)
    out.extra["b1_solve_seconds"] = time.time() - started
    out.extra["b1_status"] = name
    out.extra["b1_weighted_cost"] = (
        solver.ObjectiveValue() if name in ("OPTIMAL", "FEASIBLE") else None
    )
    out.extra["b1_proved_optimal"] = name == "OPTIMAL"

    if name not in ("OPTIMAL", "FEASIBLE"):
        out.status = STATUS_TIMEOUT if name == "UNKNOWN" else STATUS_INFEASIBLE_UNREPAIRED
        out.feasibility_status = "unknown" if name == "UNKNOWN" else "infeasible"
        out.truncated = name == "UNKNOWN"
        out.note(
            f"the elastic model itself returned {name}: no relaxation of the "
            f"relaxable families makes this instance feasible, or none was "
            f"found inside the time limit"
        )
        return out
    if name == "FEASIBLE":
        out.truncated = True
        out.note(
            "the elastic model was not proved optimal inside the time limit, so "
            "its relaxation is feasible but not known to be minimum-weight"
        )

    dropped = [k for k in jm.relaxables if solver.Value(jm.assumption[k]) == 0]
    out.selected_keys = sorted(dropped)
    out.selected_cardinality = len(dropped)
    out.selected_families = _families_of(jm, dropped)
    out.verified_feasible = True  # the elastic model solved under this relaxation

    if not dropped:
        out.status = STATUS_FEASIBLE_NO_REPAIR
        out.feasibility_status = "feasible"
        out.note("no constraint had to be dropped: the instance was already feasible")
    else:
        out.feasibility_status = "infeasible"

    # Is the minimum-weight relaxation minimal under set inclusion? Measure it.
    if dropped and len(dropped) <= 12:
        report = mcs_mod.verify_minimality(
            jm,
            dropped,
            time_limit=ctx.budgets.call_time_limit_seconds,
            workers=ctx.workers,
        )
        out.verified_minimal = report.minimal if report.verified else None
        out.extra["b1_minimality"] = {
            "verified": report.verified,
            "minimal": report.minimal,
            "necessary": report.necessary,
            "redundant": report.redundant,
            "undetermined": report.undetermined,
            "solver_calls": report.solver_calls,
        }
        if report.verified and not report.minimal:
            out.note(
                f"B1's minimum-weight relaxation is NOT minimal under set "
                f"inclusion: {report.redundant} of its {len(dropped)} members "
                f"are redundant"
            )
    elif dropped:
        out.note(
            f"minimality of B1's {len(dropped)}-constraint relaxation was not "
            f"checked: verification costs one solve per member and was skipped "
            f"above 12 members. verified_minimal is therefore unknown, not false."
        )

    _measure_repair(ctx, jm, out, out.selected_keys or [])
    return out


# ---------------------------------------------------------------------------
# B2 solver-default relaxation
# ---------------------------------------------------------------------------

def run_b2(ctx: MethodContext) -> MethodOutcome:
    out = MethodOutcome(status=STATUS_COMPLETED)
    out.note(
        "B2 is not a solver repair routine. CP-SAT provides no feasibility-repair "
        "utility, so there is no solver default to invoke. B2 solves the model "
        "with the entire relaxable family left free and no preference over what "
        "is dropped, and reports what the search happened to drop. It claims no "
        "minimality and its result depends on search order."
    )
    if ctx.lambda_value not in (None, 0.0):
        out.note("B2 has no equity term; lambda does not enter it")

    jm = JointModel(
        ctx.instance,
        demand_granularity=_model_granularity(ctx),
        overlap_encoding=ctx.overlap_encoding,
    )
    out.model_stats = jm.stats()

    # No assumptions asserted, original efficiency objective untouched.
    model = jm.m.Clone()
    model.ClearAssumptions()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = ctx.budgets.solve_time_limit_seconds
    solver.parameters.num_search_workers = ctx.workers
    started = time.time()
    status = solver.Solve(model)
    name = solver.StatusName(status)
    out.extra["b2_solve_seconds"] = time.time() - started
    out.extra["b2_status"] = name

    if name not in ("OPTIMAL", "FEASIBLE"):
        out.status = STATUS_TIMEOUT if name == "UNKNOWN" else STATUS_INFEASIBLE_UNREPAIRED
        out.feasibility_status = "unknown" if name == "UNKNOWN" else "infeasible"
        out.truncated = name == "UNKNOWN"
        out.note(f"the fully relaxed model returned {name}")
        return out

    dropped = [k for k in jm.relaxables if solver.Value(jm.assumption[k]) == 0]
    out.selected_keys = sorted(dropped)
    out.selected_cardinality = len(dropped)
    out.selected_families = _families_of(jm, dropped)
    out.verified_feasible = True
    out.verified_minimal = None  # never checked, and not claimed
    out.feasibility_status = "infeasible" if dropped else "feasible"
    if not dropped:
        out.status = STATUS_FEASIBLE_NO_REPAIR
    out.note(
        "verified_minimal is null for B2 by construction: no minimality check "
        "is performed, so it is unknown rather than false"
    )

    _measure_repair(ctx, jm, out, out.selected_keys or [])
    return out


# ---------------------------------------------------------------------------
# B3 minimum-cardinality MCS
# ---------------------------------------------------------------------------

def run_b3(ctx: MethodContext) -> MethodOutcome:
    out = MethodOutcome(status=STATUS_COMPLETED)
    out.note(
        "B3 selects the smallest correction set found. No equity term enters "
        "the selection."
    )
    if ctx.lambda_value not in (None, 0.0):
        out.note("B3 has no equity term; lambda does not enter its selection")

    result, jm, seed = _diagnose(ctx, out)
    if jm is None:
        out.status = STATUS_TIMEOUT
        return out
    if out.feasibility_status == "feasible":
        out.status = STATUS_FEASIBLE_NO_REPAIR
        out.note("the variant was feasible, so there was nothing to repair")
        return out
    if out.feasibility_status == "unknown":
        out.status = STATUS_TIMEOUT
        return out

    gen = _generate_repairs(ctx, jm, out, seed)
    if not gen or not gen.candidates:
        out.status = STATUS_INFEASIBLE_UNREPAIRED
        out.note(
            f"no correction set was produced (stop reason: "
            f"{gen.stop_reason if gen else 'not run'}); the instance remains "
            f"unrepaired and that is the recorded result"
        )
        return out

    best = min(gen.candidates, key=lambda c: (c.cardinality, c.ordinal))
    _record_selection(out, jm, best)
    if out.truncated:
        out.note(
            f"cardinality {best.cardinality} is the smallest OBSERVED, not the "
            f"minimum-cardinality correction set"
        )
    _measure_repair(ctx, jm, out, list(best.keys))
    return out


# ---------------------------------------------------------------------------
# B4 two-stage timetabling then sectioning
# ---------------------------------------------------------------------------

def _timetable_only(inst: Instance) -> Instance:
    """A copy of the instance with the student body removed from the model.

    This is what makes B4 genuinely sequential rather than a joint solve
    reported as a sequential one: stage A cannot see a single student.
    """
    out = copy.deepcopy(inst)
    out.students = {}
    return out


def run_b4(ctx: MethodContext) -> MethodOutcome:
    out = MethodOutcome(status=STATUS_COMPLETED)
    out.note(
        "B4 is sequential by construction: stage A solves a timetable from an "
        "instance with the student body removed, and stage B pins that "
        "timetable before sectioning is considered at all."
    )
    if ctx.lambda_value not in (None, 0.0):
        out.note("B4 has no equity term; lambda does not enter it")

    # ---- stage A: timetable, no students -------------------------------
    stage_a_inst = _timetable_only(ctx.instance)
    jm_a = JointModel(
        stage_a_inst,
        demand_granularity="course",
        overlap_encoding=ctx.overlap_encoding,
    )
    started = time.time()
    name_a, solver_a, _core_a = jm_a.solve(
        time_limit=ctx.budgets.solve_time_limit_seconds, workers=ctx.workers
    )
    out.extra["b4_stage_a_seconds"] = time.time() - started
    out.extra["b4_stage_a_status"] = name_a
    out.extra["b4_stage_a_relaxables"] = len(jm_a.relaxables)

    if name_a not in ("OPTIMAL", "FEASIBLE"):
        out.status = STATUS_TIMEOUT if name_a == "UNKNOWN" else STATUS_INFEASIBLE_UNREPAIRED
        out.feasibility_status = "unknown" if name_a == "UNKNOWN" else "infeasible"
        out.truncated = name_a == "UNKNOWN"
        out.note(
            f"stage A returned {name_a}: the timetable alone could not be built, "
            f"so no sectioning stage ran"
        )
        return out

    pinned_times: Dict[str, int] = {}
    pinned_rooms: Dict[str, str] = {}
    for (cid, ti), var in jm_a.x.items():
        if solver_a.Value(var) == 1:
            pinned_times[cid] = ti
    for (cid, rid), var in jm_a.y.items():
        if solver_a.Value(var) == 1:
            pinned_rooms[cid] = rid

    # ---- stage B: pin the timetable, then consider students ------------
    jm = JointModel(
        ctx.instance,
        demand_granularity=_model_granularity(ctx),
        overlap_encoding=ctx.overlap_encoding,
    )
    n_pinned = 0
    for cid, ti in pinned_times.items():
        if (cid, ti) in jm.x:
            jm.m.Add(jm.x[cid, ti] == 1)
            n_pinned += 1
    for cid, rid in pinned_rooms.items():
        if (cid, rid) in jm.y:
            jm.m.Add(jm.y[cid, rid] == 1)
    out.model_stats = jm.stats()
    out.extra["b4_pinned_classes"] = n_pinned
    out.extra["b4_pinned_rooms"] = len(pinned_rooms)
    missing = [cid for cid in ctx.instance.classes if cid not in pinned_times]
    if missing:
        out.note(
            f"{len(missing)} classes received no stage-A time and were left "
            f"unpinned (e.g. {missing[:3]})"
        )

    started = time.time()
    # Diagnoser takes no progress callback; stage-B progress is emitted here.
    ctx.emit("b4_stage_b_diagnosis_start", pinned_classes=n_pinned)
    d = Diagnoser(
        jm,
        call_time_limit=ctx.budgets.call_time_limit_seconds,
        budget_seconds=ctx.budgets.diagnosis_budget_seconds,
        workers=ctx.workers,
    )
    diag = d.diagnose(method=ctx.diagnosis_method)
    out.diagnosis_seconds = time.time() - started
    out.extra["b4_stage_b_diagnosis_status"] = diag.status
    out.extra["b4_stage_b_core_size"] = diag.core_size
    out.extra["b4_stage_b_mus_size"] = diag.mus_size
    out.extra["b4_stage_b_solver_calls"] = diag.solver_calls

    if diag.status == "FEASIBLE":
        out.status = STATUS_FEASIBLE_NO_REPAIR
        out.feasibility_status = "feasible"
        out.note(
            "with the stage-A timetable pinned, sectioning was feasible and no "
            "repair was needed"
        )
        _measure_repair(ctx, jm, out, [])
        return out
    if diag.status in ("TIMEOUT", "UNKNOWN"):
        out.status = STATUS_TIMEOUT
        out.feasibility_status = "unknown"
        out.truncated = True
        out.note(f"stage-B diagnosis ended with status {diag.status}")
        return out

    out.feasibility_status = "infeasible"
    gen = _generate_repairs(ctx, jm, out, list(diag.mus))
    if not gen or not gen.candidates:
        out.status = STATUS_INFEASIBLE_UNREPAIRED
        out.note(
            f"with the timetable fixed, no correction set was produced (stop "
            f"reason: {gen.stop_reason if gen else 'not run'})"
        )
        return out

    best = min(gen.candidates, key=lambda c: (c.cardinality, c.ordinal))
    _record_selection(out, jm, best)
    out.note(
        "B4's repair is constrained by a timetable chosen before sectioning was "
        "considered; it is not comparable to a joint repair as a bound, only as "
        "the sequential alternative"
    )
    _measure_repair(ctx, jm, out, list(best.keys))
    return out


# ---------------------------------------------------------------------------
# Proposed: MCS + OWA
# ---------------------------------------------------------------------------

def _fix_sectioning_reference(
    ctx: MethodContext, jm: JointModel, out: MethodOutcome
) -> bool:
    """Ablation A3: pin student sectioning before repair selection.

    The reference sectioning is taken from the fully relaxed model -- every
    relaxable constraint dropped -- because that is the one sectioning this
    instance is guaranteed to admit, and it is produced by the solver rather
    than by an arbitrary rule of ours. Repair then cannot re-section anyone,
    which is the mechanism A3 removes.
    """
    model = jm.m.Clone()
    model.ClearAssumptions()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = ctx.budgets.solve_time_limit_seconds
    solver.parameters.num_search_workers = ctx.workers
    name = solver.StatusName(solver.Solve(model))
    if name not in ("OPTIMAL", "FEASIBLE"):
        out.note(
            f"ablation A3 could not obtain a reference sectioning (fully relaxed "
            f"model returned {name}); sectioning was left free and the ablation "
            f"did not take effect"
        )
        out.extra["a3_applied"] = False
        return False
    pinned = 0
    for (sid, cid), var in jm.z.items():
        jm.m.Add(var == solver.Value(var))
        pinned += 1
    out.extra["a3_applied"] = True
    out.extra["a3_pinned_student_class_vars"] = pinned
    out.note(
        f"ablation A3: {pinned} student-class variables pinned to a reference "
        f"sectioning taken from the fully relaxed model, so repair cannot "
        f"re-section students"
    )
    return True


def run_proposed(ctx: MethodContext) -> MethodOutcome:
    out = MethodOutcome(status=STATUS_COMPLETED)

    result, jm, seed = _diagnose(ctx, out)
    if jm is None:
        out.status = STATUS_TIMEOUT
        return out
    if out.feasibility_status == "feasible":
        out.status = STATUS_FEASIBLE_NO_REPAIR
        out.note("the variant was feasible, so there was nothing to repair")
        return out
    if out.feasibility_status == "unknown":
        out.status = STATUS_TIMEOUT
        return out

    if ctx.ablation == config_mod.ABLATION_A3_SECTIONING_FIXED:
        _fix_sectioning_reference(ctx, jm, out)

    gen = _generate_repairs(ctx, jm, out, seed)
    if not gen or not gen.candidates:
        out.status = STATUS_INFEASIBLE_UNREPAIRED
        out.note(
            f"no correction set was produced (stop reason: "
            f"{gen.stop_reason if gen else 'not run'}); the instance remains "
            f"unrepaired and that is the recorded result"
        )
        return out

    lam = 0.0 if ctx.lambda_value is None else float(ctx.lambda_value)
    scheme = equity_mod.WeightScheme(ctx.owa_scheme)
    scored: List[Dict[str, Any]] = []
    for cand in gen.candidates:
        ev, _core = solution_mod.solve_and_evaluate(
            jm,
            relaxed_keys=list(cand.keys),
            time_limit=ctx.budgets.solve_time_limit_seconds,
            workers=ctx.workers,
        )
        if ev.status not in ("OPTIMAL", "FEASIBLE"):
            scored.append(
                {
                    "ordinal": cand.ordinal,
                    "cardinality": cand.cardinality,
                    "status": ev.status,
                    "combined_value": None,
                    "owa_value": None,
                    "efficiency_value": None,
                    "worst_incidence": None,
                }
            )
            out.note(
                f"candidate {cand.ordinal} could not be solved within "
                f"{ctx.budgets.solve_time_limit_seconds}s (status {ev.status}) "
                f"and was excluded from selection"
            )
            continue
        inc = incidence_mod.compute(jm, ev, constants=ctx.constants())
        eq = equity_mod.evaluate(
            inc.values,
            efficiency=ev.efficiency.total,
            lambda_value=lam,
            scheme=scheme,
            custom_weights=ctx.custom_weights,
        )
        scored.append(
            {
                "ordinal": cand.ordinal,
                "cardinality": cand.cardinality,
                "status": ev.status,
                "combined_value": eq.combined_value,
                "owa_value": eq.owa_value,
                "efficiency_value": eq.efficiency_value,
                "worst_incidence": eq.worst_case_incidence,
                "total_incidence": eq.total_incidence,
                "affected_students": inc.affected_count,
                "keys": list(cand.keys),
                "_candidate": cand,
                "_evaluation": ev,
                "_incidence": inc,
                "_equity": eq,
            }
        )

    usable = [s for s in scored if s.get("combined_value") is not None]
    out.extra["candidate_scores"] = [
        {k: v for k, v in s.items() if not k.startswith("_")} for s in scored
    ]
    if not usable:
        out.status = STATUS_INFEASIBLE_UNREPAIRED
        out.note(
            "every correction set found failed to solve within the time limit, "
            "so no repair could be evaluated"
        )
        return out

    chosen = min(usable, key=lambda s: (s["combined_value"], s["cardinality"], s["ordinal"]))
    _record_selection(out, jm, chosen["_candidate"])
    out.evaluation = chosen["_evaluation"]
    out.incidence = chosen["_incidence"]
    out.equity = chosen["_equity"]
    out.extra["n_candidates_scored"] = len(usable)
    out.extra["selected_ordinal"] = chosen["ordinal"]
    if len(usable) == 1:
        out.note(
            "only one correction set could be evaluated, so the equity operator "
            "had nothing to choose between; the selection is not evidence that "
            "lambda changed the outcome"
        )
    return out


# ---------------------------------------------------------------------------

DISPATCH: Dict[str, Callable[[MethodContext], MethodOutcome]] = {
    METHOD_B1: run_b1,
    METHOD_B2: run_b2,
    METHOD_B3: run_b3,
    METHOD_B4: run_b4,
    METHOD_PROPOSED: run_proposed,
}


def run(ctx: MethodContext) -> MethodOutcome:
    fn = DISPATCH.get(ctx.method)
    if fn is None:
        raise ValueError(f"unknown method {ctx.method!r}")
    return fn(ctx)
