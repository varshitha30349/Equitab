"""
Service boundary between the API and the experiments package.

The `experiments` package at the repository root is the single source of truth
for what an experiment is, how it is run and what is recorded. Nothing here
re-implements a method, a metric or an aggregation: this package puts
`experiments/` on sys.path, translates a stored configuration into an
ExperimentConfig, calls the runner, and writes the records it returns into the
database.

The JSONL file under results/raw/ remains the authoritative artefact. These
rows are a queryable mirror of it, and the path to the file is stored on the
experiment so the two can always be reconciled.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _ensure_experiments_on_path() -> Path:
    """Put the repository root on sys.path so `import experiments` works.

    Honours EQUITAB_REPO_ROOT when set; otherwise walks up from this file
    looking for a directory that contains BOTH experiments/runner.py and
    solver/equitab_solver/, which is what identifies the repository root
    unambiguously.
    """
    override = os.environ.get("EQUITAB_REPO_ROOT")
    candidates = []
    if override:
        candidates.append(Path(override))
    here = Path(__file__).resolve()
    candidates.extend(here.parents)
    candidates.append(Path("/app"))

    # Both markers are required. This package is itself called "experiments",
    # so looking only for an experiments/__init__.py would match
    # app/services/experiments and shadow the real package.
    for candidate in candidates:
        if (
            (candidate / "experiments" / "runner.py").is_file()
            and (candidate / "solver" / "equitab_solver" / "__init__.py").is_file()
        ):
            resolved = str(candidate)
            if resolved not in sys.path:
                sys.path.insert(0, resolved)
            return candidate

    raise ImportError(
        "experiments package not found. Set EQUITAB_REPO_ROOT to the "
        "repository root (the directory containing experiments/ and solver/)."
    )


REPO_ROOT = _ensure_experiments_on_path()

# results/ sits beside experiments/ unless told otherwise. Nothing is written
# outside this directory.
RESULTS_ROOT = os.environ.get("EQUITAB_RESULTS_ROOT") or str(REPO_ROOT / "results")

__all__ = ["REPO_ROOT", "RESULTS_ROOT"]
