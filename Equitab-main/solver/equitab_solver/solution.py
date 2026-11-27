"""
Solution extraction and the efficiency objective Z_eff.

Additive: nothing in model.py changes. This module reads a solved CpSolver and
turns it into plain Python, so that no OR-Tools object ever leaves the solver
package.

ON WEIGHTS
----------
Z_eff uses the instance's own soft-constraint weights (`weight_time`,
`weight_room`) applied to the time and room penalties the instance declares.
No weight is invented here.

Relaxation magnitudes — how far a class was over its limit, how many students
lost a requested course — are reported SEPARATELY in `relaxation`, because the
ITC-2019 instance format supplies no weight for them. Folding them into Z_eff
would require inventing a price, so they are left as measured quantities and
consumed by the incidence model instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .instance import Instance
from .model import (
    FAMILY_AVAIL,
    FAMILY_DEMAND,
    FAMILY_LIMIT,
    FAMILY_ROOMCAP,
    JointModel,
)


@dataclass
class ClassAssignment:
    class_id: str
    course_id: str
    time_index: Optional[int] = None
    days: Optional[str] = None
    start: Optional[int] = None
    length: Optional[int] = None
    weeks: Optional[str] = None
    time_penalty: int = 0
    room_id: Optional[str] = None
    room_penalty: int = 0
    room_capacity: Optional[int] = None
    enrolled: int = 0
    limit: Optional[int] = None

    @property
    def over_limit(self) -> int:
        if self.limit is None:
            return 0
        return max(0, self.enrolled - self.limit)

    @property
    def over_room_capacity(self) -> int:
        if self.room_capacity is None:
            return 0
        return max(0, self.enrolled - self.room_capacity)


@dataclass
class EfficiencyCost:
    """Z_eff decomposed. `total` is the instance objective, nothing else."""

    time_penalty: float = 0.0
    room_penalty: float = 0.0

    @property
    def total(self) -> float:
        return self.time_penalty + self.room_penalty

    def as_dict(self) -> Dict[str, float]:
        return {
            "time_penalty": self.time_penalty,
            "room_penalty": self.room_penalty,
            "total": self.total,
        }


@dataclass
class RelaxationMagnitudes:
    """How far each relaxed family was actually stretched.

    Measured quantities, not costs: the instance format declares no weight for
    them, so they are reported rather than priced.
    """

    class_limit_excess: int = 0
    room_capacity_excess: int = 0
    availability_violations: int = 0
    unmet_course_demands: int = 0
    per_class_limit_excess: Dict[str, int] = field(default_factory=dict)
    per_class_room_excess: Dict[str, int] = field(default_factory=dict)
    unmet_by_student: Dict[str, List[str]] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, int]:
        return {
            "class_limit_excess": self.class_limit_excess,
            "room_capacity_excess": self.room_capacity_excess,
            "availability_violations": self.availability_violations,
            "unmet_course_demands": self.unmet_course_demands,
        }


@dataclass
class SolutionEvaluation:
    status: str
    objective_value: Optional[float]
    best_bound: Optional[float]
    classes: Dict[str, ClassAssignment]
    student_classes: Dict[str, List[str]]
    efficiency: EfficiencyCost
    relaxation: RelaxationMagnitudes
    relaxed_keys: List[str]

    @property
    def optimality_gap(self) -> Optional[float]:
        """Relative gap, or None when it cannot be defined."""
        if self.objective_value is None or self.best_bound is None:
            return None
        denom = abs(self.objective_value)
        if denom < 1e-9:
            return 0.0 if abs(self.best_bound) < 1e-9 else None
        return abs(self.objective_value - self.best_bound) / denom


def _solver_value(solver, var) -> int:
    try:
        return int(solver.Value(var))
    except Exception:  # noqa: BLE001 - variable absent from the solution
        return 0


def evaluate(
    jm: JointModel,
    solver,
    status: str,
    relaxed_keys: Optional[Sequence[str]] = None,
) -> SolutionEvaluation:
    """Turn a solved model into plain data.

    `relaxed_keys` is the set of relaxable constraints that were NOT asserted,
    i.e. the repair under evaluation. Pass an empty sequence for a baseline solve.
    """
    inst: Instance = jm.inst
    relaxed = list(relaxed_keys or [])
    relaxed_set: Set[str] = set(relaxed)

    classes: Dict[str, ClassAssignment] = {}
    student_classes: Dict[str, List[str]] = {}
    eff = EfficiencyCost()
    rel = RelaxationMagnitudes()

    if status not in ("OPTIMAL", "FEASIBLE"):
        return SolutionEvaluation(
            status=status,
            objective_value=None,
            best_bound=None,
            classes={},
            student_classes={},
            efficiency=eff,
            relaxation=rel,
            relaxed_keys=relaxed,
        )

    # ---- student assignment ------------------------------------------
    enrolment: Dict[str, int] = {cid: 0 for cid in inst.classes}
    for (sid, cid), var in jm.z.items():
        if _solver_value(solver, var) == 1:
            student_classes.setdefault(sid, []).append(cid)
            enrolment[cid] = enrolment.get(cid, 0) + 1
    for sid in inst.students:
        student_classes.setdefault(sid, [])
        student_classes[sid].sort()

    # ---- class assignment --------------------------------------------
    for cid, k in inst.classes.items():
        ca = ClassAssignment(
            class_id=cid,
            course_id=k.course_id,
            enrolled=enrolment.get(cid, 0),
            limit=k.limit if k.limit < 10**9 else None,
        )
        for ti, t in enumerate(k.times):
            if _solver_value(solver, jm.x[cid, ti]) == 1:
                ca.time_index = ti
                ca.days, ca.start, ca.length, ca.weeks = t.days, t.start, t.length, t.weeks
                ca.time_penalty = t.penalty
                eff.time_penalty += inst.weight_time * t.penalty
                break
        for ro in k.rooms:
            if _solver_value(solver, jm.y[cid, ro.room_id]) == 1:
                ca.room_id = ro.room_id
                ca.room_penalty = ro.penalty
                room = inst.rooms.get(ro.room_id)
                ca.room_capacity = room.capacity if room else None
                eff.room_penalty += inst.weight_room * ro.penalty
                break
        classes[cid] = ca

    # ---- relaxation magnitudes ---------------------------------------
    for key in relaxed_set:
        r = jm.relaxables.get(key)
        if r is None:
            continue
        if r.family == FAMILY_LIMIT and r.class_id:
            excess = classes[r.class_id].over_limit if r.class_id in classes else 0
            if excess:
                rel.per_class_limit_excess[r.class_id] = excess
                rel.class_limit_excess += excess
        elif r.family == FAMILY_ROOMCAP and r.class_id:
            excess = (
                classes[r.class_id].over_room_capacity if r.class_id in classes else 0
            )
            if excess:
                rel.per_class_room_excess[r.class_id] = excess
                rel.room_capacity_excess += excess
        elif r.family == FAMILY_AVAIL:
            rel.availability_violations += 1

    # ---- unmet demand -------------------------------------------------
    # Counted from the solution rather than from the relaxed set, so that a
    # course-granularity relaxation reports who actually lost a course.
    for sid, student in inst.students.items():
        assigned = set(student_classes.get(sid, []))
        for course_id in student.course_ids:
            course = inst.courses.get(course_id)
            if course is None:
                continue
            got_any = False
            for cfg in course.configs:
                for sp in cfg.subparts:
                    if assigned & set(sp.class_ids):
                        got_any = True
                        break
                if got_any:
                    break
            if not got_any:
                rel.unmet_course_demands += 1
                rel.unmet_by_student.setdefault(sid, []).append(course_id)

    objective = None
    bound = None
    try:
        objective = float(solver.ObjectiveValue())
        bound = float(solver.BestObjectiveBound())
    except Exception:  # noqa: BLE001 - model has no objective terms
        objective = eff.total
        bound = eff.total

    return SolutionEvaluation(
        status=status,
        objective_value=objective,
        best_bound=bound,
        classes=classes,
        student_classes=student_classes,
        efficiency=eff,
        relaxation=rel,
        relaxed_keys=relaxed,
    )


def solve_and_evaluate(
    jm: JointModel,
    relaxed_keys: Optional[Sequence[str]] = None,
    time_limit: float = 60.0,
    workers: int = 2,
) -> Tuple[SolutionEvaluation, List[str]]:
    """Solve with `relaxed_keys` dropped from the assumptions, then evaluate.

    Returns (evaluation, solver_core_keys).
    """
    relaxed = set(relaxed_keys or [])
    assume = [k for k in jm.relaxables if k not in relaxed]
    status, solver, core = jm.solve(
        assume=assume, time_limit=time_limit, workers=workers
    )
    return evaluate(jm, solver, status, sorted(relaxed)), core
