"""
Repair incidence: gamma_s(Gamma), the burden a repair places on each student.

This is the quantity the whole framework exists to make visible. Two repairs of
identical total burden can fall very differently across students, and the equity
model acts on exactly that difference.

ATTRIBUTION IS AN ASSUMPTION, NOT A DERIVATION
----------------------------------------------
Every constant below is a modelling choice. They are exposed as parameters on
`AttributionConstants`, persisted with every evaluation, and must be reported in
any sensitivity analysis. Nothing here is hidden inside the code.

The rules:

  class_limit     each student in the over-subscribed class bears
                  theta_limit * excess / enrolled
  room_capacity   as above, excess measured against the assigned room's capacity
  availability    students in a class displaced by an availability relaxation
                  bear theta_availability * (that class's time penalty)
  course_demand   a student who does not receive a requested course bears
                  theta_demand * course_weight(course)

`course_weight` defaults to 1.0 for every course because the ITC-2019 format
carries no credit value. Supplying a real weight map is the correct move when
the institution has one; inventing one here would not be.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional

from .instance import Instance
from .model import (
    FAMILY_AVAIL,
    FAMILY_DEMAND,
    FAMILY_LIMIT,
    FAMILY_ROOMCAP,
    JointModel,
)
from .solution import SolutionEvaluation


@dataclass
class AttributionConstants:
    theta_limit: float = 1.0
    theta_room_capacity: float = 1.0
    theta_availability: float = 1.0
    theta_demand: float = 1.0

    def as_dict(self) -> Dict[str, float]:
        return {
            "theta_limit": self.theta_limit,
            "theta_room_capacity": self.theta_room_capacity,
            "theta_availability": self.theta_availability,
            "theta_demand": self.theta_demand,
        }


@dataclass
class IncidenceContribution:
    family: str
    amount: float
    source: str          # the modelling element the burden came from


@dataclass
class StudentIncidence:
    student_id: str
    burden: float
    contributions: List[IncidenceContribution] = field(default_factory=list)

    def breakdown(self) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for c in self.contributions:
            out[c.family] = out.get(c.family, 0.0) + c.amount
        return out


@dataclass
class IncidenceVector:
    """gamma(Gamma) over the whole student body.

    Every student appears, including those bearing zero. An equity operator over
    a vector that silently dropped the unaffected would be measuring the wrong
    population.
    """

    students: List[StudentIncidence]
    constants: AttributionConstants

    @property
    def values(self) -> List[float]:
        return [s.burden for s in self.students]

    @property
    def total(self) -> float:
        return sum(self.values)

    @property
    def worst(self) -> float:
        return max(self.values) if self.students else 0.0

    @property
    def affected_count(self) -> int:
        return sum(1 for s in self.students if s.burden > 0)

    def sorted_desc(self) -> List[float]:
        return sorted(self.values, reverse=True)

    def as_dict(self) -> Dict[str, float]:
        return {s.student_id: s.burden for s in self.students}


def compute(
    jm: JointModel,
    evaluation: SolutionEvaluation,
    constants: Optional[AttributionConstants] = None,
    course_weight: Optional[Mapping[str, float]] = None,
) -> IncidenceVector:
    """Attribute the cost of a repair to individual students.

    Reads the solved assignment rather than the relaxed-key list alone, so that
    a course-granularity relaxation still reports which students actually lost
    something.
    """
    inst: Instance = jm.inst
    k = constants or AttributionConstants()
    weights = course_weight or {}

    per_student: Dict[str, StudentIncidence] = {
        sid: StudentIncidence(student_id=sid, burden=0.0) for sid in inst.students
    }

    def add(sid: str, family: str, amount: float, source: str) -> None:
        if amount <= 0 or sid not in per_student:
            return
        rec = per_student[sid]
        rec.burden += amount
        rec.contributions.append(
            IncidenceContribution(family=family, amount=amount, source=source)
        )

    # which students sit in which class, from the solution
    members: Dict[str, List[str]] = {}
    for sid, class_ids in evaluation.student_classes.items():
        for cid in class_ids:
            members.setdefault(cid, []).append(sid)

    # ---- class limit over-subscription --------------------------------
    for cid, excess in evaluation.relaxation.per_class_limit_excess.items():
        occupants = members.get(cid, [])
        if not occupants or excess <= 0:
            continue
        share = k.theta_limit * excess / len(occupants)
        for sid in occupants:
            add(sid, FAMILY_LIMIT, share, f"class {cid} over its limit by {excess}")

    # ---- room capacity over-subscription ------------------------------
    for cid, excess in evaluation.relaxation.per_class_room_excess.items():
        occupants = members.get(cid, [])
        if not occupants or excess <= 0:
            continue
        share = k.theta_room_capacity * excess / len(occupants)
        for sid in occupants:
            add(
                sid,
                FAMILY_ROOMCAP,
                share,
                f"class {cid} exceeds its room capacity by {excess}",
            )

    # ---- availability relaxation --------------------------------------
    for key in evaluation.relaxed_keys:
        r = jm.relaxables.get(key)
        if r is None or r.family != FAMILY_AVAIL or not r.class_id:
            continue
        ca = evaluation.classes.get(r.class_id)
        if ca is None:
            continue
        degradation = k.theta_availability * float(ca.time_penalty)
        for sid in members.get(r.class_id, []):
            add(
                sid,
                FAMILY_AVAIL,
                degradation,
                f"class {r.class_id} placed in a period its room is unavailable",
            )

    # ---- unmet course demand ------------------------------------------
    for sid, courses in evaluation.relaxation.unmet_by_student.items():
        for course_id in courses:
            amount = k.theta_demand * float(weights.get(course_id, 1.0))
            add(sid, FAMILY_DEMAND, amount, f"did not receive requested course {course_id}")

    ordered = [per_student[sid] for sid in sorted(per_student)]
    return IncidenceVector(students=ordered, constants=k)
