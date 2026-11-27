"""
Conflict diagnosis: minimal unsatisfiable subset extraction.

Implements Algorithm 1 of the paper (deletion filtering over an
assumption set) and the QuickXplain-style divide-and-conquer alternative
of Junker (AAAI 2004), so the two can be compared rather than one assumed
better.

Definitions kept distinct, per Section V-B of the paper:
  - unsat core        : what the solver returns; sufficient, not minimal
  - MUS               : set-inclusion minimal infeasible subset
  - minimum-cardinality conflict : smallest MUS (NOT computed here)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from .model import JointModel, Relaxable


@dataclass
class DiagnosisResult:
    status: str                       # FEASIBLE | MUS | TIMEOUT | UNKNOWN
    core: List[str] = field(default_factory=list)      # raw solver core
    mus: List[str] = field(default_factory=list)       # minimised
    solver_calls: int = 0
    core_seconds: float = 0.0
    minimise_seconds: float = 0.0

    @property
    def total_seconds(self) -> float:
        return self.core_seconds + self.minimise_seconds

    @property
    def core_size(self) -> int:
        return len(self.core)

    @property
    def mus_size(self) -> int:
        return len(self.mus)


class Diagnoser:
    def __init__(
        self,
        jm: JointModel,
        call_time_limit: float = 30.0,
        budget_seconds: float = 600.0,
        workers: int = 2,
    ):
        self.jm = jm
        self.call_time_limit = call_time_limit
        self.budget_seconds = budget_seconds
        self.workers = workers
        self.calls = 0
        self._t_start = 0.0

    # ------------------------------------------------------------------

    def _infeasible(self, keys: Sequence[str]) -> Optional[bool]:
        """True if infeasible, False if feasible, None if undetermined."""
        self.calls += 1
        status, _, _ = self.jm.solve(
            assume=keys, time_limit=self.call_time_limit, workers=self.workers
        )
        if status == "INFEASIBLE":
            return True
        if status in ("OPTIMAL", "FEASIBLE"):
            return False
        return None

    def _out_of_budget(self) -> bool:
        return (time.time() - self._t_start) > self.budget_seconds

    # ------------------------------------------------------------------

    def diagnose(self, method: str = "deletion") -> DiagnosisResult:
        """Extract one MUS. `method` is 'deletion' or 'quickxplain'."""
        self.calls = 0
        self._t_start = time.time()

        t0 = time.time()
        status, _, core = self.jm.solve(
            time_limit=self.call_time_limit, workers=self.workers
        )
        self.calls += 1
        core_seconds = time.time() - t0

        if status in ("OPTIMAL", "FEASIBLE"):
            return DiagnosisResult(
                status="FEASIBLE", solver_calls=self.calls, core_seconds=core_seconds
            )
        if status != "INFEASIBLE":
            return DiagnosisResult(
                status="UNKNOWN", solver_calls=self.calls, core_seconds=core_seconds
            )

        t1 = time.time()
        if method == "quickxplain":
            mus = self._quickxplain(core)
        else:
            mus = self._deletion(core)
        minimise_seconds = time.time() - t1

        return DiagnosisResult(
            status="TIMEOUT" if mus is None else "MUS",
            core=list(core),
            mus=list(mus or []),
            solver_calls=self.calls,
            core_seconds=core_seconds,
            minimise_seconds=minimise_seconds,
        )

    # ------------------------------------------------------------------

    def _deletion(self, core: Sequence[str]) -> Optional[List[str]]:
        """Algorithm 1. O(|core|) solver calls."""
        mus = list(core)
        for k in list(core):
            if self._out_of_budget():
                return None
            trial = [x for x in mus if x != k]
            if not trial:
                continue
            verdict = self._infeasible(trial)
            if verdict is True:
                mus = trial          # k was not needed
            # verdict False -> k is required; verdict None -> keep it (safe)
        return mus

    def _quickxplain(self, core: Sequence[str]) -> Optional[List[str]]:
        """Junker's divide-and-conquer preferred explanation.

        Logarithmic in favourable cases. Preference order is the order of
        `core`; earlier constraints are preferred (kept) over later ones.
        """
        core = list(core)
        if not core:
            return []
        if self._infeasible([]) is True:
            return []                       # infeasible without any assumption
        return self._qx(background=[], delta=core, candidates=core)

    def _qx(
        self, background: List[str], delta: List[str], candidates: List[str]
    ) -> Optional[List[str]]:
        if self._out_of_budget():
            return None
        if delta and self._infeasible(background) is True:
            return []
        if len(candidates) == 1:
            return list(candidates)
        split = len(candidates) // 2
        c1, c2 = candidates[:split], candidates[split:]
        d1 = self._qx(background + c1, c1, c2)
        if d1 is None:
            return None
        d2 = self._qx(background + d1, d1, c1)
        if d2 is None:
            return None
        return d2 + d1

    # ------------------------------------------------------------------

    def explain(self, keys: Sequence[str]) -> List[str]:
        """Render a conflict in domain vocabulary (Section V-F)."""
        return [self.jm.relaxables[k].description for k in keys]

    def by_family(self, keys: Sequence[str]) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for k in keys:
            fam = self.jm.relaxables[k].family
            out[fam] = out.get(fam, 0) + 1
        return out
