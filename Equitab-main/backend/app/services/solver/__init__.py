"""
Service boundary between the FastAPI application and the research solver.

The solver package under solver/equitab_solver is the single source of truth
for optimisation logic. Nothing in this package re-implements a model, a
conflict procedure or an aggregation; it adapts, schedules and maps.

No OR-Tools object crosses this boundary. Routes call services; services call
the solver; services return plain Python or ORM rows.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _ensure_solver_on_path() -> Path:
    """Put solver/ on sys.path without requiring an install step.

    Honours EQUITAB_SOLVER_PATH when set (the Docker image sets PYTHONPATH
    instead); otherwise walks up from this file to the repository root.
    """
    override = os.environ.get("EQUITAB_SOLVER_PATH")
    candidates = []
    if override:
        candidates.append(Path(override))
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidates.append(parent / "solver")
    candidates.append(Path("/app/solver"))

    for candidate in candidates:
        if (candidate / "equitab_solver" / "__init__.py").is_file():
            resolved = str(candidate)
            if resolved not in sys.path:
                sys.path.insert(0, resolved)
            return candidate

    raise ImportError(
        "equitab_solver package not found. Set EQUITAB_SOLVER_PATH to the "
        "directory containing it."
    )


SOLVER_ROOT = _ensure_solver_on_path()

__all__ = ["SOLVER_ROOT"]
