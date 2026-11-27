"""
Diagnosis strategies, including the two-level scheme.

WHY TWO LEVELS EXISTS
---------------------
Measured during development (2 vCPU, CP-SAT 9.15, 2 workers, synthetic):

  300 students, student granularity : 1290 relaxables, TIMEOUT at 420s, no MUS
  300 students, course granularity  :  105 relaxables, 4-constraint MUS in 56s
  300 students, two-level refinement:  196 relaxables, 91-member MUS in 187s

Coarsening demand relaxables to one per course fixes both scalability and
readability, and the conflict size stops growing with the instance. But a coarse
repair is blunt — drop the course for everyone — while the equity model needs
per-student incidence.

So the granularity of the relaxable family controls explanation size and repair
resolution simultaneously, and they trade against each other. The two-level
strategy is the resolution: diagnose coarse, then refine to student granularity
inside the implicated courses only.

Do not remove this.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional

from .instance import Instance
from .model import JointModel
from .mus import Diagnoser, DiagnosisResult


class Granularity(str, Enum):
    COURSE = "course"
    STUDENT = "student"
    TWO_LEVEL = "two_level"


@dataclass
class LevelResult:
    granularity: str
    status: str
    core_size: int
    mus_size: int
    solver_calls: int
    seconds: float
    n_relaxables: int
    mus_keys: List[str] = field(default_factory=list)
    explanation: List[str] = field(default_factory=list)
    family_counts: Dict[str, int] = field(default_factory=dict)
    # Provenance captured against THIS level's model. The two-level strategy
    # builds a different model per level, so a level-1 key (course-granularity)
    # does not exist in the refined level-2 model. Carrying provenance here is
    # what stops those members being silently dropped when they are persisted.
    mus_provenance: List[Dict[str, Optional[str]]] = field(default_factory=list)


@dataclass
class StrategyResult:
    strategy: Granularity
    method: str
    status: str
    level_1: Optional[LevelResult] = None
    level_2: Optional[LevelResult] = None
    implicated_courses: List[str] = field(default_factory=list)

    @property
    def total_seconds(self) -> float:
        return (self.level_1.seconds if self.level_1 else 0.0) + (
            self.level_2.seconds if self.level_2 else 0.0
        )

    @property
    def total_solver_calls(self) -> int:
        return (self.level_1.solver_calls if self.level_1 else 0) + (
            self.level_2.solver_calls if self.level_2 else 0
        )

    @property
    def final(self) -> Optional[LevelResult]:
        """The level whose conflict the caller should use.

        For two-level that is the refinement, because it carries the per-student
        provenance the incidence model needs.
        """
        return self.level_2 or self.level_1

    def as_dict(self) -> Dict[str, object]:
        return {
            "strategy": self.strategy.value,
            "method": self.method,
            "status": self.status,
            "implicated_courses": self.implicated_courses,
            "level_1_runtime": self.level_1.seconds if self.level_1 else None,
            "level_2_runtime": self.level_2.seconds if self.level_2 else None,
            "total_runtime": self.total_seconds,
            "level_1_mus_size": self.level_1.mus_size if self.level_1 else None,
            "level_2_mus_size": self.level_2.mus_size if self.level_2 else None,
            "total_solver_calls": self.total_solver_calls,
        }


def _run_level(
    inst: Instance,
    granularity: str,
    method: str,
    call_time_limit: float,
    budget_seconds: float,
    workers: int,
    restrict_to: Optional[List[str]] = None,
    overlap_encoding: str = "pairwise",
) -> tuple[LevelResult, JointModel]:
    started = time.time()
    jm = JointModel(
        inst,
        demand_granularity="course" if restrict_to is not None else granularity,
        restrict_to=restrict_to,
        overlap_encoding=overlap_encoding,
    )
    d = Diagnoser(
        jm,
        call_time_limit=call_time_limit,
        budget_seconds=budget_seconds,
        workers=workers,
    )
    r: DiagnosisResult = d.diagnose(method=method)
    provenance = []
    for key in r.mus:
        rel = jm.relaxables.get(key)
        if rel is None:
            continue
        provenance.append(
            {
                "key": key,
                "family": rel.family,
                "description": rel.description,
                "class_id": rel.class_id,
                "course_id": rel.course_id,
                "student_id": rel.student_id,
                "room_id": rel.room_id,
            }
        )
    return (
        LevelResult(
            granularity=("refined" if restrict_to is not None else granularity),
            status=r.status,
            core_size=r.core_size,
            mus_size=r.mus_size,
            solver_calls=r.solver_calls,
            seconds=time.time() - started,
            n_relaxables=len(jm.relaxables),
            mus_keys=list(r.mus),
            explanation=d.explain(r.mus) if r.mus else [],
            family_counts=d.by_family(r.mus) if r.mus else {},
            mus_provenance=provenance,
        ),
        jm,
    )


def diagnose(
    inst: Instance,
    strategy: Granularity = Granularity.TWO_LEVEL,
    method: str = "deletion",
    call_time_limit: float = 30.0,
    budget_seconds: float = 900.0,
    workers: int = 2,
    overlap_encoding: str = "pairwise",
    progress: Optional[Callable[[str, dict], None]] = None,
) -> tuple[StrategyResult, JointModel]:
    """Run a diagnosis strategy and return its result plus the model to reuse.

    The returned JointModel is the one whose relaxable keys the conflict refers
    to, so repair generation and incidence can be run against it directly.
    """

    def emit(stage: str, **data):
        if progress:
            progress(stage, data)

    if strategy in (Granularity.COURSE, Granularity.STUDENT):
        emit("level_1_start", granularity=strategy.value)
        level, jm = _run_level(
            inst,
            strategy.value,
            method,
            call_time_limit,
            budget_seconds,
            workers,
            overlap_encoding=overlap_encoding,
        )
        emit("level_1_done", status=level.status, mus_size=level.mus_size)
        return (
            StrategyResult(
                strategy=strategy, method=method, status=level.status, level_1=level
            ),
            jm,
        )

    # ---- two-level -----------------------------------------------------
    emit("level_1_start", granularity="course")
    level_1, jm1 = _run_level(
        inst,
        "course",
        method,
        call_time_limit,
        budget_seconds,
        workers,
        overlap_encoding=overlap_encoding,
    )
    emit("level_1_done", status=level_1.status, mus_size=level_1.mus_size)

    result = StrategyResult(
        strategy=Granularity.TWO_LEVEL,
        method=method,
        status=level_1.status,
        level_1=level_1,
    )

    if level_1.status != "MUS":
        # feasible, timed out, or undetermined: nothing to refine
        return result, jm1

    implicated = sorted(
        {
            p["course_id"]
            for p in level_1.mus_provenance
            if p.get("course_id")
        }
    )
    result.implicated_courses = implicated

    if not implicated:
        # conflict involves no course-scoped constraint; refinement has no target
        result.status = level_1.status
        return result, jm1

    remaining = max(1.0, budget_seconds - level_1.seconds)
    emit("level_2_start", courses=implicated, budget=remaining)
    level_2, jm2 = _run_level(
        inst,
        "course",
        method,
        call_time_limit,
        remaining,
        workers,
        restrict_to=implicated,
        overlap_encoding=overlap_encoding,
    )
    emit("level_2_done", status=level_2.status, mus_size=level_2.mus_size)

    result.level_2 = level_2
    result.status = level_2.status
    return result, jm2
