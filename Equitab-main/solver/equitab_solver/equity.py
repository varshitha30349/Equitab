"""
Equitable aggregation: OWA, the lambda objective, and the price of equitable repair.

OWA (Yager 1988) aggregates a sorted vector under a weight vector:

    OWA_w(gamma) = sum_k w_k * gamma_[k]      with gamma_[1] >= ... >= gamma_[n]

With DECREASING weights the operator is equitable: moving burden from a less
affected student to a more affected one never decreases it. Two limiting cases
anchor the family — uniform weights give the arithmetic mean, and (1,0,...,0)
gives the maximum. Both are asserted in the tests.

No fairness index is invented here. Gini is computed only as a secondary
post-hoc statistic and never drives selection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Sequence


class WeightScheme(str, Enum):
    UNIFORM = "uniform"
    DECREASING = "decreasing"
    WORST_CASE = "worst_case"
    CUSTOM = "custom"


class PoERStatus(str, Enum):
    OK = "ok"
    UNDEFINED_ZERO_BASELINE = "undefined_zero_baseline"
    NOT_AVAILABLE = "not_available"


# ---------------------------------------------------------------------------
# weights
# ---------------------------------------------------------------------------

def validate_weights(weights: Sequence[float], tolerance: float = 1e-9) -> None:
    """w_k >= 0 and sum w_k == 1. Raises ValueError, never silently normalises."""
    if not weights:
        raise ValueError("weight vector is empty")
    bad = [i for i, w in enumerate(weights) if w < 0 or not math.isfinite(w)]
    if bad:
        raise ValueError(f"weights must be finite and non-negative; offending indices {bad[:5]}")
    total = sum(weights)
    if abs(total - 1.0) > tolerance:
        raise ValueError(f"weights must sum to 1, got {total!r}")


def build_weights(
    n: int,
    scheme: WeightScheme = WeightScheme.DECREASING,
    custom: Optional[Sequence[float]] = None,
) -> List[float]:
    """Construct a weight vector of length n.

    DECREASING uses linearly decreasing weights k -> (n - k + 1), normalised.
    They are strictly decreasing, which is the condition under which the
    operator is equitable.
    """
    if n <= 0:
        raise ValueError("n must be positive")

    if scheme == WeightScheme.CUSTOM:
        if custom is None:
            raise ValueError("custom scheme requires an explicit weight vector")
        w = list(custom)
        if len(w) != n:
            raise ValueError(f"custom weights have length {len(w)}, expected {n}")
        validate_weights(w)
        return w

    if scheme == WeightScheme.UNIFORM:
        return [1.0 / n] * n

    if scheme == WeightScheme.WORST_CASE:
        return [1.0] + [0.0] * (n - 1)

    denom = n * (n + 1) / 2.0
    return [(n - i) / denom for i in range(n)]


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------

def owa(values: Sequence[float], weights: Sequence[float]) -> float:
    """OWA over `values`, sorted descending, under `weights`."""
    if len(values) != len(weights):
        raise ValueError(
            f"length mismatch: {len(values)} values, {len(weights)} weights"
        )
    validate_weights(weights)
    ordered = sorted(values, reverse=True)
    return sum(w * v for w, v in zip(weights, ordered))


def theta_k(values: Sequence[float], k: int) -> float:
    """Sum of the k largest components — the cumulative ordered value.

    This is the quantity whose linear programming representation makes an OWA
    objective embeddable in a mixed-integer model.
    """
    if k <= 0:
        return 0.0
    return sum(sorted(values, reverse=True)[:k])


def gini(values: Sequence[float]) -> Optional[float]:
    """Secondary descriptive statistic. Reported, never optimised against."""
    n = len(values)
    if n == 0:
        return None
    total = sum(values)
    if total <= 0:
        return 0.0
    ordered = sorted(values)
    weighted = sum((i + 1) * v for i, v in enumerate(ordered))
    return (2.0 * weighted) / (n * total) - (n + 1.0) / n


# ---------------------------------------------------------------------------
# objective
# ---------------------------------------------------------------------------

@dataclass
class EquityEvaluation:
    lambda_value: float
    scheme: WeightScheme
    owa_value: float
    efficiency_value: float
    combined_value: float
    worst_case_incidence: float
    total_incidence: float
    mean_incidence: float
    gini_value: Optional[float]
    tail_levels: Dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        return {
            "lambda": self.lambda_value,
            "scheme": self.scheme.value,
            "owa_value": self.owa_value,
            "efficiency_value": self.efficiency_value,
            "combined_value": self.combined_value,
            "worst_case_incidence": self.worst_case_incidence,
            "total_incidence": self.total_incidence,
            "mean_incidence": self.mean_incidence,
            "gini": self.gini_value,
            "tail_levels": self.tail_levels,
        }


def combined_objective(
    efficiency: float, owa_value: float, lambda_value: float
) -> float:
    """(1 - lambda) * Z_eff + lambda * OWA(gamma)."""
    if not 0.0 <= lambda_value <= 1.0:
        raise ValueError(f"lambda must lie in [0, 1], got {lambda_value!r}")
    return (1.0 - lambda_value) * efficiency + lambda_value * owa_value


def evaluate(
    incidence_values: Sequence[float],
    efficiency: float,
    lambda_value: float,
    scheme: WeightScheme = WeightScheme.DECREASING,
    custom_weights: Optional[Sequence[float]] = None,
    tail_fractions: Sequence[float] = (0.01, 0.05, 0.10),
) -> EquityEvaluation:
    """Full evaluation of one repair at one lambda."""
    n = len(incidence_values)
    if n == 0:
        raise ValueError("incidence vector is empty")

    weights = build_weights(n, scheme, custom_weights)
    owa_value = owa(incidence_values, weights)

    tails: Dict[str, float] = {}
    for frac in tail_fractions:
        k = max(1, int(round(frac * n)))
        tails[f"top_{int(frac * 100)}pct_mean"] = theta_k(incidence_values, k) / k

    return EquityEvaluation(
        lambda_value=lambda_value,
        scheme=scheme,
        owa_value=owa_value,
        efficiency_value=efficiency,
        combined_value=combined_objective(efficiency, owa_value, lambda_value),
        worst_case_incidence=max(incidence_values),
        total_incidence=sum(incidence_values),
        mean_incidence=sum(incidence_values) / n,
        gini_value=gini(incidence_values),
        tail_levels=tails,
    )


# ---------------------------------------------------------------------------
# price of equitable repair
# ---------------------------------------------------------------------------

@dataclass
class PoERResult:
    status: PoERStatus
    value: Optional[float]
    baseline_efficiency: Optional[float]
    selected_efficiency: Optional[float]

    def as_dict(self) -> Dict[str, object]:
        return {
            "status": self.status.value,
            "value": self.value,
            "baseline_efficiency": self.baseline_efficiency,
            "selected_efficiency": self.selected_efficiency,
        }


def price_of_equitable_repair(
    efficiency_at_lambda: Optional[float],
    efficiency_at_zero: Optional[float],
    tolerance: float = 1e-12,
) -> PoERResult:
    """PoER = [Z_eff(Gamma*(lambda)) - Z_eff(Gamma*(0))] / Z_eff(Gamma*(0)).

    A zero baseline makes the ratio undefined; it is reported as such with a
    machine-readable status rather than as NaN or infinity, so nothing
    unrenderable ever reaches the frontend.
    """
    if efficiency_at_lambda is None or efficiency_at_zero is None:
        return PoERResult(
            status=PoERStatus.NOT_AVAILABLE,
            value=None,
            baseline_efficiency=efficiency_at_zero,
            selected_efficiency=efficiency_at_lambda,
        )
    if abs(efficiency_at_zero) <= tolerance:
        return PoERResult(
            status=PoERStatus.UNDEFINED_ZERO_BASELINE,
            value=None,
            baseline_efficiency=efficiency_at_zero,
            selected_efficiency=efficiency_at_lambda,
        )
    value = (efficiency_at_lambda - efficiency_at_zero) / efficiency_at_zero
    if not math.isfinite(value):
        return PoERResult(
            status=PoERStatus.NOT_AVAILABLE,
            value=None,
            baseline_efficiency=efficiency_at_zero,
            selected_efficiency=efficiency_at_lambda,
        )
    return PoERResult(
        status=PoERStatus.OK,
        value=value,
        baseline_efficiency=efficiency_at_zero,
        selected_efficiency=efficiency_at_lambda,
    )
