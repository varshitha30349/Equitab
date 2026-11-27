"""
Minimal correction sets by implicit hitting sets.

A minimal correction set (MCS) is a set Gamma of relaxable constraints whose
relaxation restores feasibility, where no proper subset of Gamma does. By the
hitting-set duality of Reiter (1987), developed algorithmically by Liffiton and
Sakallah (2008):

    Gamma is an MCS  <=>  Gamma is a minimal hitting set of the family of MUSes

Each MUS is a reason the instance is impossible; a repair must break every
reason, so it must contain at least one constraint from every MUS, and a
minimal repair contains no more than it must.

TERMINOLOGY — these are four different things and are kept apart:
    IIS                            a solver-returned infeasible subsystem
    MUS                            minimal by SET INCLUSION, not cardinality
    minimum-cardinality conflict   the smallest MUS; not computed here
    MCS                            minimal correction set

HONESTY ABOUT ENUMERATION
-------------------------
Generation stops on a budget, not on exhaustion, unless the hitting-set
subproblem itself proves there is nothing left. `GenerationResult.exhaustive`
records which happened, and `stop_reason` says why. Never describe a
budget-truncated run as complete enumeration.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, FrozenSet, List, Optional, Sequence, Set

from ortools.sat.python import cp_model

from .model import JointModel
from .mus import Diagnoser


# ---------------------------------------------------------------------------
# minimal hitting set
# ---------------------------------------------------------------------------

def minimum_hitting_set(
    sets: Sequence[Sequence[str]],
    universe: Optional[Sequence[str]] = None,
    blocked: Optional[Sequence[FrozenSet[str]]] = None,
    time_limit: float = 10.0,
) -> Optional[List[str]]:
    """Smallest set hitting every member of `sets`.

    Solved exactly as a tiny set-cover model; the ground set is the union of the
    collected MUSes, which stays small even when the instance does not.
    `blocked` excludes hitting sets already returned, so generation can continue
    past the first answer.

    Returns None when no admissible hitting set exists (every candidate blocked).
    """
    if not sets:
        return []

    ground: List[str] = sorted({k for s in sets for k in s}) if universe is None else list(universe)
    index = {k: i for i, k in enumerate(ground)}

    m = cp_model.CpModel()
    pick = [m.NewBoolVar(f"h{i}") for i in range(len(ground))]

    for s in sets:
        members = [pick[index[k]] for k in s if k in index]
        if not members:
            return None          # a MUS we cannot hit with this ground set
        m.AddBoolOr(members)

    for b in blocked or []:
        # forbid exactly this set: at least one member out, or one non-member in
        lits = []
        for k in ground:
            if k in b:
                lits.append(pick[index[k]].Not())
            else:
                lits.append(pick[index[k]])
        m.AddBoolOr(lits)

    m.Minimize(sum(pick))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_search_workers = 1
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return [ground[i] for i in range(len(ground)) if solver.Value(pick[i]) == 1]


def greedy_hitting_set(sets: Sequence[Sequence[str]]) -> List[str]:
    """Fallback: pick the most frequent uncovered element until all are hit.

    Not minimum-cardinality, and not guaranteed minimal — callers must still run
    verify_minimality on the result.
    """
    remaining = [set(s) for s in sets]
    chosen: List[str] = []
    while remaining:
        counts: Dict[str, int] = {}
        for s in remaining:
            for k in s:
                counts[k] = counts.get(k, 0) + 1
        best = max(counts, key=lambda k: counts[k])
        chosen.append(best)
        remaining = [s for s in remaining if best not in s]
    return chosen


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------

@dataclass
class MinimalityReport:
    verified: bool
    minimal: bool
    necessary: List[str] = field(default_factory=list)
    redundant: List[str] = field(default_factory=list)
    undetermined: List[str] = field(default_factory=list)
    solver_calls: int = 0
    seconds: float = 0.0


@dataclass
class RepairCandidate:
    ordinal: int
    keys: List[str]
    feasible: bool
    minimality: MinimalityReport
    solver_seconds: float = 0.0

    @property
    def cardinality(self) -> int:
        return len(self.keys)

    @property
    def is_minimal(self) -> bool:
        """True only when verification ran AND confirmed minimality.

        An unverified candidate is never reported as minimal.
        """
        return self.minimality.verified and self.minimality.minimal


@dataclass
class GenerationResult:
    candidates: List[RepairCandidate] = field(default_factory=list)
    conflicts: List[List[str]] = field(default_factory=list)
    solver_calls: int = 0
    seconds: float = 0.0
    exhaustive: bool = False
    stop_reason: str = "not_started"

    @property
    def n_candidates(self) -> int:
        return len(self.candidates)


# ---------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------

def verify_minimality(
    jm: JointModel,
    keys: Sequence[str],
    time_limit: float = 30.0,
    workers: int = 2,
) -> MinimalityReport:
    """Check that every member of a correction set is necessary.

    For each c in Gamma, restore c and re-solve. If the instance becomes
    infeasible, c was necessary. If it stays feasible, Gamma is not minimal.
    An undetermined solve leaves the member unresolved and the whole report
    unverified, because a guess here would mislabel a candidate.
    """
    started = time.time()
    keys = list(keys)
    report = MinimalityReport(verified=True, minimal=True)

    if not keys:
        report.seconds = time.time() - started
        return report

    for k in keys:
        trial = [x for x in keys if x != k]           # restore k
        assume = [a for a in jm.relaxables if a not in set(trial)]
        status, _, _ = jm.solve(
            assume=assume, time_limit=time_limit, workers=workers
        )
        report.solver_calls += 1
        if status == "INFEASIBLE":
            report.necessary.append(k)
        elif status in ("OPTIMAL", "FEASIBLE"):
            report.redundant.append(k)
            report.minimal = False
        else:
            report.undetermined.append(k)
            report.verified = False

    report.seconds = time.time() - started
    return report


def shrink_to_minimal(
    jm: JointModel,
    keys: Sequence[str],
    time_limit: float = 30.0,
    workers: int = 2,
) -> List[str]:
    """Drop redundant members until the correction set is minimal.

    Used when the hitting set is not minimum-cardinality, which the greedy
    fallback can produce.
    """
    current = list(keys)
    for k in list(current):
        trial = [x for x in current if x != k]
        assume = [a for a in jm.relaxables if a not in set(trial)]
        status, _, _ = jm.solve(assume=assume, time_limit=time_limit, workers=workers)
        if status in ("OPTIMAL", "FEASIBLE"):
            current = trial          # k was not needed in the repair
    return current


# ---------------------------------------------------------------------------
# generation
# ---------------------------------------------------------------------------

def generate(
    jm: JointModel,
    max_candidates: int = 5,
    budget_seconds: float = 600.0,
    call_time_limit: float = 30.0,
    workers: int = 2,
    seed_conflicts: Optional[Sequence[Sequence[str]]] = None,
    verify: bool = True,
    duplicate_patience: int = 3,
    progress: Optional[Callable[[str, dict], None]] = None,
) -> GenerationResult:
    """Implicit hitting set loop.

        U = {}                       collected MUSes
        R = {}                       confirmed repairs
        while budget:
            Gamma = minimal_hitting_set(U)
            solve with Gamma relaxed
            feasible   -> verify Gamma minimal, record it, block it, continue
            infeasible -> extract a MUS, add to U

    Usable repairs appear before the conflict family has been enumerated, which
    matters because complete enumeration is not expected to be tractable.
    """
    started = time.time()
    result = GenerationResult()
    conflicts: List[List[str]] = [list(c) for c in (seed_conflicts or [])]
    blocked: List[FrozenSet[str]] = []
    # Blocking a correction set forces the next hitting set to be larger, and
    # shrinking that one can collapse it back onto a set already recorded.
    # `seen` keeps those out of the result instead of reporting a duplicate.
    seen: Set[FrozenSet[str]] = set()
    consecutive_duplicates = 0
    diagnoser = Diagnoser(
        jm, call_time_limit=call_time_limit, budget_seconds=budget_seconds, workers=workers
    )

    def emit(stage: str, **data):
        if progress:
            progress(stage, data)

    # Seed with one conflict if none supplied.
    if not conflicts:
        emit("diagnosing", iteration=0)
        first = diagnoser.diagnose("deletion")
        result.solver_calls += first.solver_calls
        if first.status == "FEASIBLE":
            result.stop_reason = "instance_feasible"
            result.exhaustive = True
            result.seconds = time.time() - started
            return result
        if first.status != "MUS":
            result.stop_reason = f"initial_diagnosis_{first.status.lower()}"
            result.seconds = time.time() - started
            return result
        conflicts.append(list(first.mus))

    iteration = 0
    while True:
        if time.time() - started > budget_seconds:
            result.stop_reason = "budget_seconds_exhausted"
            break
        if len(result.candidates) >= max_candidates:
            result.stop_reason = "candidate_limit_reached"
            break

        iteration += 1
        emit("hitting_set", iteration=iteration, conflicts=len(conflicts))

        gamma = minimum_hitting_set(conflicts, blocked=blocked, time_limit=call_time_limit)
        if gamma is None:
            # no admissible hitting set remains: every one has been returned
            result.stop_reason = "hitting_sets_exhausted"
            result.exhaustive = True
            break

        emit("testing_repair", iteration=iteration, size=len(gamma))
        t0 = time.time()
        assume = [k for k in jm.relaxables if k not in set(gamma)]
        status, _, _ = jm.solve(
            assume=assume, time_limit=call_time_limit, workers=workers
        )
        solve_seconds = time.time() - t0
        result.solver_calls += 1

        if status in ("OPTIMAL", "FEASIBLE"):
            report = (
                verify_minimality(jm, gamma, call_time_limit, workers)
                if verify
                else MinimalityReport(verified=False, minimal=False)
            )
            result.solver_calls += report.solver_calls

            if verify and report.verified and not report.minimal:
                # greedy or blocked search produced a superset; shrink and retest
                gamma = shrink_to_minimal(jm, gamma, call_time_limit, workers)
                report = verify_minimality(jm, gamma, call_time_limit, workers)
                result.solver_calls += report.solver_calls

            signature = frozenset(gamma)
            if signature in seen:
                # shrinking landed on a repair already reported; block the set
                # that produced it and keep searching rather than duplicating
                blocked.append(signature)
                consecutive_duplicates += 1
                emit("duplicate_skipped", size=len(gamma))
                if consecutive_duplicates >= duplicate_patience:
                    # repeated collapse onto known repairs is strong evidence
                    # the small correction sets have been found. Reported as a
                    # stop reason, never as proof of complete enumeration.
                    result.stop_reason = "repeated_duplicates"
                    break
                continue
            seen.add(signature)
            consecutive_duplicates = 0

            result.candidates.append(
                RepairCandidate(
                    ordinal=len(result.candidates),
                    keys=sorted(gamma),
                    feasible=True,
                    minimality=report,
                    solver_seconds=solve_seconds,
                )
            )
            blocked.append(signature)
            emit("repair_found", ordinal=len(result.candidates) - 1, size=len(gamma))

        elif status == "INFEASIBLE":
            emit("diagnosing", iteration=iteration)
            # diagnose the residual problem with gamma still relaxed
            sub = Diagnoser(
                jm,
                call_time_limit=call_time_limit,
                budget_seconds=max(1.0, budget_seconds - (time.time() - started)),
                workers=workers,
            )
            new_mus = _diagnose_with_relaxed(sub, jm, gamma)
            result.solver_calls += sub.calls
            if not new_mus:
                result.stop_reason = "could_not_extract_further_conflict"
                break
            conflicts.append(new_mus)
        else:
            result.stop_reason = f"solver_{status.lower()}"
            break

    result.conflicts = conflicts
    result.seconds = time.time() - started
    if result.stop_reason == "not_started":
        result.stop_reason = "completed"
    return result


def _diagnose_with_relaxed(
    diagnoser: Diagnoser, jm: JointModel, relaxed: Sequence[str]
) -> List[str]:
    """Extract a MUS from the subproblem in which `relaxed` is already dropped.

    The returned conflict is expressed over the still-asserted constraints, so
    it is a genuinely new reason not hit by the current candidate.
    """
    relaxed_set = set(relaxed)
    keys = [k for k in jm.relaxables if k not in relaxed_set]

    status, _, core = jm.solve(
        assume=keys,
        time_limit=diagnoser.call_time_limit,
        workers=diagnoser.workers,
    )
    diagnoser.calls += 1
    if status != "INFEASIBLE":
        return []

    # deletion filtering restricted to the residual assumption set
    mus = list(core) if core else list(keys)
    import time as _time

    t_start = _time.time()
    for k in list(mus):
        if _time.time() - t_start > diagnoser.budget_seconds:
            break
        trial = [x for x in mus if x != k]
        if not trial:
            continue
        st, _, _ = jm.solve(
            assume=trial,
            time_limit=diagnoser.call_time_limit,
            workers=diagnoser.workers,
        )
        diagnoser.calls += 1
        if st == "INFEASIBLE":
            mus = trial
    return mus
