"""
Translation between solver objects and the API's stable representation.

No OR-Tools object and no solver dataclass crosses into FastAPI. Everything
here returns plain dicts that the Pydantic schemas accept.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.services.solver import SOLVER_ROOT  # noqa: F401 - sets sys.path

from equitab_solver import mcs, solution as sol, strategies  # noqa: E402
from equitab_solver.model import JointModel  # noqa: E402


def strategy_to_dict(result: strategies.StrategyResult) -> Dict[str, Any]:
    out = result.as_dict()
    out["level_1"] = _level_to_dict(result.level_1)
    out["level_2"] = _level_to_dict(result.level_2)
    return out


def _level_to_dict(level) -> Optional[Dict[str, Any]]:
    if level is None:
        return None
    return {
        "granularity": level.granularity,
        "status": level.status,
        "core_size": level.core_size,
        "mus_size": level.mus_size,
        "solver_calls": level.solver_calls,
        "seconds": level.seconds,
        "n_relaxables": level.n_relaxables,
        "explanation": level.explanation,
        "family_counts": level.family_counts,
    }


def generation_to_dict(result: mcs.GenerationResult) -> Dict[str, Any]:
    return {
        "n_candidates": result.n_candidates,
        "n_conflicts": len(result.conflicts),
        "solver_calls": result.solver_calls,
        "seconds": result.seconds,
        # explicit: a budget-truncated search is not complete enumeration
        "exhaustive": result.exhaustive,
        "stop_reason": result.stop_reason,
        "candidates": [
            {
                "ordinal": c.ordinal,
                "cardinality": c.cardinality,
                "feasible": c.feasible,
                "minimality_checked": c.minimality.verified,
                "minimal": c.is_minimal,
                "necessary": len(c.minimality.necessary),
                "redundant": len(c.minimality.redundant),
                "undetermined": len(c.minimality.undetermined),
                "solver_seconds": c.solver_seconds,
            }
            for c in result.candidates
        ],
    }


def schedule_to_dict(
    evaluation: sol.SolutionEvaluation, limit: Optional[int] = None
) -> Dict[str, Any]:
    """The repaired schedule, as plain rows."""
    items = list(evaluation.classes.values())
    if limit is not None:
        items = items[:limit]
    return {
        "status": evaluation.status,
        "objective_value": evaluation.objective_value,
        "optimality_gap": evaluation.optimality_gap,
        "efficiency": evaluation.efficiency.as_dict(),
        "relaxation": evaluation.relaxation.as_dict(),
        "n_classes": len(evaluation.classes),
        "classes": [
            {
                "class_ref": c.class_id,
                "course_ref": c.course_id,
                "days": c.days,
                "start": c.start,
                "length": c.length,
                "weeks": c.weeks,
                "room_ref": c.room_id,
                "enrolled": c.enrolled,
                "limit": c.limit,
                "room_capacity": c.room_capacity,
                "over_limit": c.over_limit,
                "over_room_capacity": c.over_room_capacity,
                "time_penalty": c.time_penalty,
                "room_penalty": c.room_penalty,
            }
            for c in items
        ],
    }


def explain_keys(jm: JointModel, keys: List[str]) -> List[str]:
    """Domain-level rendering, template-based and provenance-driven."""
    out: List[str] = []
    for k in keys:
        r = jm.relaxables.get(k)
        if r is not None:
            out.append(r.description)
    return out
