"""
EQUITAB experimental evaluation engine.

This package orchestrates experiments. It contains NO optimisation
mathematics: every solve, diagnosis, repair, incidence and equity computation
is delegated to `equitab_solver`, which remains the single source of truth.

It deliberately has no database dependency, so experiments can be executed in
environments without PostgreSQL, Redis or Docker. The backend wraps this
package; it does not reimplement it.
"""

from __future__ import annotations

import os
import sys


def _bootstrap_solver_path() -> None:
    """Make `equitab_solver` importable when running from a source checkout.

    Mirrors the convention used by backend/app/services/solver: an explicit
    EQUITAB_SOLVER_PATH wins, otherwise the sibling `solver/` directory is
    used. Nothing is installed and nothing is copied.
    """
    try:
        import equitab_solver  # noqa: F401
        return
    except Exception:
        pass
    candidates = []
    env = os.environ.get("EQUITAB_SOLVER_PATH")
    if env:
        candidates.append(env)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(os.path.dirname(here), "solver"))
    for path in candidates:
        if os.path.isdir(os.path.join(path, "equitab_solver")) and path not in sys.path:
            sys.path.insert(0, path)
            return


_bootstrap_solver_path()

__all__ = ["config", "record", "instances", "methods", "runner", "summarize", "cli"]
