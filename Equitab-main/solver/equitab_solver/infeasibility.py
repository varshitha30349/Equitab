"""
Controlled infeasibility induction.

The ITC-2019 instances are constructed to be feasible, so infeasible instances
must be produced deliberately and reproducibly. Two procedures are provided,
matching Section VI-A of the paper.

  capacity_tighten(inst, beta)  - scale room capacities and class enrolment
                                  limits by beta < 1, mirroring the
                                  over-subscription reported in practice.
  demand_broaden(inst, extra)   - add course requests per student, following
                                  the mechanism by which Steiner et al. report
                                  infeasibility arising.

Both take a seed and are deterministic.
"""

from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from .instance import Instance


@dataclass
class InductionResult:
    instance: Instance
    parameter: float
    description: str


def capacity_tighten(inst: Instance, beta: float) -> InductionResult:
    """Scale every room capacity and class limit by beta, rounding down but
    never below 1."""
    out = copy.deepcopy(inst)
    for room in out.rooms.values():
        room.capacity = max(1, int(math.floor(room.capacity * beta)))
    for k in out.classes.values():
        if k.limit < 10**9:
            k.limit = max(1, int(math.floor(k.limit * beta)))
    return InductionResult(
        instance=out,
        parameter=beta,
        description=f"capacity tightening at beta={beta:.3f}",
    )


def demand_broaden(inst: Instance, extra_per_student: int, seed: int = 0) -> InductionResult:
    """Give each student `extra_per_student` additional course requests drawn
    from courses they do not already take."""
    rng = random.Random(seed)
    out = copy.deepcopy(inst)
    all_courses = list(out.courses)
    for s in out.students.values():
        available = [c for c in all_courses if c not in s.course_ids]
        rng.shuffle(available)
        s.course_ids.extend(available[:extra_per_student])
    return InductionResult(
        instance=out,
        parameter=float(extra_per_student),
        description=f"demand broadening by {extra_per_student} extra courses per student",
    )


def find_threshold(
    inst: Instance,
    is_infeasible: Callable[[Instance], bool],
    lo: float = 0.05,
    hi: float = 1.0,
    tol: float = 0.01,
    induce: Callable[[Instance, float], InductionResult] = capacity_tighten,
) -> Tuple[float, List[Tuple[float, bool]]]:
    """Binary search for the largest parameter value that still yields an
    infeasible instance.

    We want instances that are *just* infeasible: an instance made infeasible
    by a drastic scaling has many overlapping causes and its conflicts say
    little. Returns (threshold, trace).
    """
    trace: List[Tuple[float, bool]] = []

    inf_lo = is_infeasible(induce(inst, lo).instance)
    trace.append((lo, inf_lo))
    if not inf_lo:
        return float("nan"), trace          # even the tightest is feasible

    inf_hi = is_infeasible(induce(inst, hi).instance)
    trace.append((hi, inf_hi))
    if inf_hi:
        return hi, trace                    # infeasible even untouched

    while hi - lo > tol:
        mid = (lo + hi) / 2.0
        inf = is_infeasible(induce(inst, mid).instance)
        trace.append((mid, inf))
        if inf:
            lo = mid
        else:
            hi = mid
    return lo, trace
