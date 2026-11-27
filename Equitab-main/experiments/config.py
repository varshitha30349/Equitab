"""
Declarative experiment configuration.

Every parameter that changes a measurement is written down in a YAML file and
copied into each record, because a number without its configuration is not a
result. Nothing is inferred: if a configuration omits a required parameter the
loader raises rather than choosing a value on the author's behalf.

An experiment is a cross product:

    instances  x  methods  x  lambdas  x  granularities  x  repeats

Each cell produces exactly one ExperimentRecord. Lambda values are never
collapsed: each is solved and recorded separately, because the relationship
between lambda and the selected repair is a measurement, not an assumption.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import yaml

from .record import ALL_METHODS, METHOD_PROPOSED

# Only the proposed method has a lambda in its objective. Running a baseline
# once per lambda would produce several identical rows and invite the reader to
# treat a flat line as evidence that lambda does not matter for it, when in
# fact lambda never entered it. Baselines are therefore run once with
# lambda_value recorded as null.
LAMBDA_SENSITIVE_METHODS = frozenset({METHOD_PROPOSED})

# --- ablations -------------------------------------------------------------
# Each ablation removes exactly one mechanism, so the comparison isolates it.

ABLATION_NONE = "none"
ABLATION_A1_LAMBDA_ZERO = "a1_lambda_zero"          # equity term removed
ABLATION_A2_RAW_CORE = "a2_raw_core"                # skip MUS minimisation
ABLATION_A3_SECTIONING_FIXED = "a3_sectioning_fixed"  # no joint re-sectioning
ABLATION_A4_TWO_LEVEL_DISABLED = "a4_two_level_disabled"  # single granularity

ALL_ABLATIONS = (
    ABLATION_NONE,
    ABLATION_A1_LAMBDA_ZERO,
    ABLATION_A2_RAW_CORE,
    ABLATION_A3_SECTIONING_FIXED,
    ABLATION_A4_TWO_LEVEL_DISABLED,
)

ABLATION_LABEL = {
    ABLATION_NONE: "full method",
    ABLATION_A1_LAMBDA_ZERO: "A1 equity term removed (lambda = 0)",
    ABLATION_A2_RAW_CORE: "A2 raw solver core, no MUS minimisation",
    ABLATION_A3_SECTIONING_FIXED: "A3 sectioning held fixed during repair",
    ABLATION_A4_TWO_LEVEL_DISABLED: "A4 two-level diagnosis disabled",
}

# Default elastic weights for B1. Tiered rather than uniform, following the
# practice reported by Steiner et al. (CEJOR 2025) of pricing an additional
# section far above a capacity overflow. They are DEFAULTS, written into every
# record, and are not claimed to be the weights any institution uses.
DEFAULT_ELASTIC_WEIGHTS: Dict[str, float] = {
    "class_limit": 100.0,
    "room_capacity": 200.0,
    "availability": 50.0,
    "course_demand": 1000.0,
}


class ConfigError(ValueError):
    """Raised when a configuration is incomplete or self-contradictory."""


@dataclass
class InstanceSpec:
    """Where an instance comes from, and how it was made infeasible.

    source
        'synthetic'  built by equitab_solver.generate from `generator`
        'benchmark'  parsed from `path`, an ITC-2019 XML file
    """

    label: str
    source: str
    generator: Optional[Dict[str, Any]] = None
    path: Optional[str] = None
    induction_method: str = "none"
    induction_parameter: Optional[float] = None
    induction_seed: int = 0

    def validate(self) -> None:
        if self.source not in ("synthetic", "benchmark"):
            raise ConfigError(
                f"instance '{self.label}': source must be 'synthetic' or "
                f"'benchmark', got {self.source!r}"
            )
        if self.source == "synthetic" and not self.generator:
            raise ConfigError(
                f"instance '{self.label}': synthetic source requires a "
                f"'generator' block; nothing is defaulted"
            )
        if self.source == "benchmark" and not self.path:
            raise ConfigError(
                f"instance '{self.label}': benchmark source requires 'path' to "
                f"an actual ITC-2019 file. Benchmark results are not produced "
                f"from synthetic instances."
            )
        if self.induction_method not in ("none", "capacity_tighten", "demand_broaden"):
            raise ConfigError(
                f"instance '{self.label}': unknown induction method "
                f"{self.induction_method!r}"
            )
        if self.induction_method != "none" and self.induction_parameter is None:
            raise ConfigError(
                f"instance '{self.label}': {self.induction_method} requires an "
                f"explicit 'induction_parameter'"
            )


@dataclass
class Budgets:
    """Every bound that can truncate a measurement, in one place."""

    solve_time_limit_seconds: float = 60.0
    call_time_limit_seconds: float = 30.0
    # Wall clock allowed for building the CP-SAT model before a cell is
    # abandoned. Separate from the solve limit because on the largest ITC-2019
    # instances construction, not search, is what fails.
    construction_time_limit_seconds: float = 600.0
    # Recorded, not enforced by this process: the memory the run was given.
    # An out-of-memory outcome is only interpretable against it.
    memory_limit_mb: Optional[int] = None
    diagnosis_budget_seconds: float = 900.0
    repair_budget_seconds: float = 600.0
    max_candidates: int = 5
    # How many consecutive duplicate hitting sets mcs.generate tolerates before
    # concluding the search is going in circles. Raising it buys candidate
    # diversity with solver calls. Exposed because with few candidates the
    # equity operator has nothing to choose between, and a selection made from
    # a single candidate is not evidence that lambda mattered.
    duplicate_patience: int = 3

    def validate(self) -> None:
        for name in (
            "solve_time_limit_seconds",
            "call_time_limit_seconds",
            "diagnosis_budget_seconds",
            "repair_budget_seconds",
        ):
            if getattr(self, name) <= 0:
                raise ConfigError(f"budgets.{name} must be positive")
        if self.max_candidates < 1:
            raise ConfigError("budgets.max_candidates must be at least 1")
        if self.construction_time_limit_seconds <= 0:
            raise ConfigError("budgets.construction_time_limit_seconds must be positive")
        if self.memory_limit_mb is not None and self.memory_limit_mb <= 0:
            raise ConfigError("budgets.memory_limit_mb must be positive when given")
        if self.duplicate_patience < 1:
            raise ConfigError("budgets.duplicate_patience must be at least 1")


@dataclass
class ExperimentConfig:
    name: str
    description: str = ""
    instances: List[InstanceSpec] = field(default_factory=list)
    methods: List[str] = field(default_factory=list)
    lambdas: List[float] = field(default_factory=lambda: [0.0, 0.25, 0.5, 0.75, 1.0])
    granularities: List[str] = field(default_factory=lambda: ["two_level"])
    diagnosis_method: str = "deletion"
    owa_scheme: str = "decreasing"
    custom_weights: Optional[List[float]] = None
    attribution_constants: Dict[str, float] = field(
        default_factory=lambda: {
            "theta_limit": 1.0,
            "theta_room_capacity": 1.0,
            "theta_availability": 1.0,
            "theta_demand": 1.0,
        }
    )
    elastic_weights: Dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_ELASTIC_WEIGHTS)
    )
    ablation: str = ABLATION_NONE
    # Which exact overlap encoding every model in this experiment is built
    # with. Frozen in Phase 4A: the proposed method is measured under the
    # hybrid encoding, and the encoding is written into every record so that no
    # row's scalability figure can be read against the wrong formulation. The
    # SOLVER's own default remains "pairwise"; this is an experiment-level
    # choice, stated here rather than inherited.
    overlap_encoding: str = "hybrid"
    budgets: Budgets = field(default_factory=Budgets)
    repeats: int = 1
    workers: int = 2
    seed: int = 0

    # ------------------------------------------------------------------
    def validate(self) -> None:
        if not self.name:
            raise ConfigError("config requires a 'name'")
        if not self.instances:
            raise ConfigError("config requires at least one instance")
        if not self.methods:
            raise ConfigError("config requires at least one method")
        for m in self.methods:
            if m not in ALL_METHODS:
                raise ConfigError(
                    f"unknown method {m!r}; known methods are {list(ALL_METHODS)}"
                )
        for lam in self.lambdas:
            if not 0.0 <= lam <= 1.0:
                raise ConfigError(f"lambda must lie in [0, 1], got {lam}")
        if not self.lambdas:
            raise ConfigError("config requires at least one lambda value")
        for g in self.granularities:
            if g not in ("course", "student", "two_level"):
                raise ConfigError(f"unknown diagnosis granularity {g!r}")
        if self.overlap_encoding not in ("pairwise", "arithmetic", "hybrid"):
            raise ConfigError(
                f"unknown overlap_encoding {self.overlap_encoding!r}; must be "
                f"'pairwise', 'arithmetic' or 'hybrid'"
            )
        if self.diagnosis_method not in ("deletion", "quickxplain"):
            raise ConfigError(
                f"diagnosis_method must be 'deletion' or 'quickxplain', got "
                f"{self.diagnosis_method!r}"
            )
        if self.owa_scheme not in ("uniform", "decreasing", "worst_case", "custom"):
            raise ConfigError(f"unknown owa_scheme {self.owa_scheme!r}")
        if self.owa_scheme == "custom" and not self.custom_weights:
            raise ConfigError("owa_scheme 'custom' requires 'custom_weights'")
        if self.ablation not in ALL_ABLATIONS:
            raise ConfigError(
                f"unknown ablation {self.ablation!r}; known: {list(ALL_ABLATIONS)}"
            )
        if self.repeats < 1:
            raise ConfigError("repeats must be at least 1")
        if self.workers < 1:
            raise ConfigError("workers must be at least 1")
        self.budgets.validate()
        for spec in self.instances:
            spec.validate()
        if self.ablation == ABLATION_A1_LAMBDA_ZERO and self.lambdas != [0.0]:
            # A1 *is* lambda = 0. Carrying other lambdas would make the
            # ablation label a lie about what was run.
            raise ConfigError(
                "ablation a1_lambda_zero must declare 'lambdas: [0.0]' "
                "explicitly, so the record cannot disagree with its label"
            )
        if self.ablation == ABLATION_A4_TWO_LEVEL_DISABLED and "two_level" in self.granularities:
            raise ConfigError(
                "ablation a4_two_level_disabled cannot include the 'two_level' "
                "granularity it is meant to remove"
            )

    def cells(self) -> List[Dict[str, Any]]:
        """Expand the cross product into one dict per planned record."""
        out: List[Dict[str, Any]] = []
        for spec in self.instances:
            for method in self.methods:
                lams: List[Optional[float]] = (
                    list(self.lambdas)
                    if method in LAMBDA_SENSITIVE_METHODS
                    else [None]
                )
                for gran in self.granularities:
                    for lam in lams:
                        for rep in range(self.repeats):
                            out.append(
                                {
                                    "instance": spec,
                                    "method": method,
                                    "granularity": gran,
                                    "lambda_value": lam,
                                    "run_index": rep,
                                }
                            )
        return out

    def as_dict(self) -> Dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)


# --- loading ---------------------------------------------------------------

def from_dict(data: Dict[str, Any]) -> ExperimentConfig:
    if not isinstance(data, dict):
        raise ConfigError("configuration must be a YAML mapping")

    raw_instances = data.get("instances")
    if raw_instances is None and "instance" in data:
        raw_instances = [data["instance"]]
    if raw_instances is None:
        raw_instances = []

    specs: List[InstanceSpec] = []
    for i, item in enumerate(raw_instances):
        if not isinstance(item, dict):
            raise ConfigError(f"instances[{i}] must be a mapping")
        induction = item.get("induction") or {}
        specs.append(
            InstanceSpec(
                label=str(item.get("label") or item.get("name") or f"instance_{i}"),
                source=str(item.get("source", "")),
                generator=item.get("generator"),
                path=item.get("path"),
                induction_method=str(induction.get("method", "none")),
                induction_parameter=(
                    float(induction["parameter"])
                    if induction.get("parameter") is not None
                    else None
                ),
                induction_seed=int(induction.get("seed", 0)),
            )
        )

    budgets_raw = data.get("budgets") or {}
    unknown_budget = set(budgets_raw) - {
        "solve_time_limit_seconds",
        "call_time_limit_seconds",
        "diagnosis_budget_seconds",
        "repair_budget_seconds",
        "max_candidates",
        "duplicate_patience",
        "construction_time_limit_seconds",
        "memory_limit_mb",
    }
    if unknown_budget:
        raise ConfigError(f"unknown budget keys: {sorted(unknown_budget)}")
    budgets = Budgets(**budgets_raw)

    cfg = ExperimentConfig(
        name=str(data.get("name", "")),
        description=str(data.get("description", "")),
        instances=specs,
        methods=list(data.get("methods") or []),
        lambdas=[float(x) for x in (data.get("lambdas") or [0.0, 0.25, 0.5, 0.75, 1.0])],
        granularities=list(data.get("granularities") or ["two_level"]),
        diagnosis_method=str(data.get("diagnosis_method", "deletion")),
        owa_scheme=str(data.get("owa_scheme", "decreasing")),
        custom_weights=(
            [float(x) for x in data["custom_weights"]]
            if data.get("custom_weights")
            else None
        ),
        attribution_constants={
            **ExperimentConfig.__dataclass_fields__[
                "attribution_constants"
            ].default_factory(),
            **(data.get("attribution_constants") or {}),
        },
        elastic_weights={
            **DEFAULT_ELASTIC_WEIGHTS,
            **(data.get("elastic_weights") or {}),
        },
        ablation=str(data.get("ablation", ABLATION_NONE)),
        overlap_encoding=str(
            data.get(
                "overlap_encoding",
                ExperimentConfig.__dataclass_fields__["overlap_encoding"].default,
            )
        ),
        budgets=budgets,
        repeats=int(data.get("repeats", 1)),
        workers=int(data.get("workers", 2)),
        seed=int(data.get("seed", 0)),
    )
    cfg.validate()
    return cfg


def load(path: str) -> ExperimentConfig:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    cfg = from_dict(data or {})
    return cfg
