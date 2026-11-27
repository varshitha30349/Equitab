"""
Aggregation of raw records into the tables the paper needs.

Everything here is DERIVED. A summary never introduces a number that is not a
function of the records it was given, and it never fills a gap: where a cell
has no measurement the aggregate is null, and `n_measured` says how many
records the aggregate was computed from. An average over three of five runs is
reported as an average over three.

Three honesty flags propagate upward:

  any_truncated          a table whose inputs include a budget-truncated search
  any_non_exhaustive     a table whose inputs include a non-exhaustive
                         correction-set enumeration
  benchmark              false unless every contributing record came from an
                         actual parsed ITC-2019 file
"""

from __future__ import annotations

import csv
import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .record import ALL_STATUSES, METHOD_LABEL, ExperimentRecord


# ---------------------------------------------------------------------------
# price of equitable repair
# ---------------------------------------------------------------------------

def attach_poer(records: List[ExperimentRecord]) -> None:
    """Fill price_of_equitable_repair, which needs two records to exist.

    PoER compares the efficiency of the repair selected at a given lambda with
    the one selected at lambda = 0 on the SAME instance, method, diagnosis
    granularity and repeat. A record with no lambda-zero sibling is left with
    status 'not_available' rather than a number computed against something
    else.

    It is applied over whatever set of records it is given, and is idempotent,
    so a run executed in several invocations gets the correct value once the
    whole results file is summarised.
    """
    from equitab_solver.equity import price_of_equitable_repair

    baselines: Dict[Any, Optional[float]] = {}
    for r in records:
        if r.lambda_value == 0.0:
            key = (
                r.instance_fingerprint,
                r.method,
                r.diagnosis_granularity,
                r.run_index,
            )
            baselines[key] = r.efficiency_value

    for r in records:
        if r.lambda_value is None:
            r.poer_value = None
            r.poer_status = "not_available"
            r.note(
                "price of equitable repair is undefined for a method with no "
                "lambda in its objective"
            )
            continue
        key = (
            r.instance_fingerprint,
            r.method,
            r.diagnosis_granularity,
            r.run_index,
        )
        if key not in baselines:
            r.poer_value = None
            r.poer_status = "not_available"
            r.note(
                "no lambda = 0 record was available for this instance, method "
                "and granularity when this record was written, so the price of "
                "equitable repair has no baseline here; the summary recomputes "
                "it over the whole results file"
            )
            continue
        res = price_of_equitable_repair(r.efficiency_value, baselines[key])
        r.poer_value = res.value
        r.poer_status = res.status.value


def poer_table(records: List[ExperimentRecord]) -> List[Dict[str, Any]]:
    """One row per record that has a lambda, with its PoER and baseline."""
    rows = []
    for r in sorted(
        (r for r in records if r.lambda_value is not None),
        key=lambda r: (r.method, r.instance_fingerprint or "", r.lambda_value),
    ):
        rows.append(
            {
                "method": r.method,
                "instance_fingerprint": r.instance_fingerprint,
                "diagnosis_granularity": r.diagnosis_granularity,
                "run_index": r.run_index,
                "lambda_value": r.lambda_value,
                "efficiency_value": r.efficiency_value,
                "poer_value": r.poer_value,
                "poer_status": r.poer_status,
                "selected_cardinality": r.selected_cardinality,
                "owa_value": r.owa_value,
                "worst_incidence": r.worst_incidence,
                "total_incidence": r.total_incidence,
                "truncated": r.truncated,
            }
        )
    return rows


def _mean(values: Sequence[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return statistics.fmean(vals) if vals else None


def _median(values: Sequence[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if vals else None


def _n(values: Sequence[Optional[float]]) -> int:
    return sum(1 for v in values if v is not None)


def _agg(records: List[ExperimentRecord], label: str) -> Dict[str, Any]:
    """One row of any comparison table."""
    out: Dict[str, Any] = {
        "label": label,
        "n_records": len(records),
        "statuses": {
            s: sum(1 for r in records if r.status == s)
            for s in ALL_STATUSES
            if any(r.status == s for r in records)
        },
        "any_truncated": any(r.truncated for r in records),
        "any_non_exhaustive": any(
            r.repair_exhaustive is False for r in records
        ),
        "benchmark": bool(records) and all(r.instance_is_benchmark for r in records),
    }
    for field_name in (
        "selected_cardinality",
        "efficiency_value",
        "total_incidence",
        "worst_incidence",
        "mean_incidence",
        "gini",
        "owa_value",
        "combined_value",
        "affected_students",
        "n_candidates",
        "wall_seconds",
        "diagnosis_seconds",
        "repair_seconds",
        "level_1_mus_size",
        "level_2_mus_size",
        "level_1_seconds",
        "level_2_seconds",
        "diagnosis_solver_calls",
        "repair_solver_calls",
        "poer_value",
    ):
        values = [getattr(r, field_name) for r in records]
        out[field_name] = {
            "mean": _mean(values),
            "median": _median(values),
            "min": min((v for v in values if v is not None), default=None),
            "max": max((v for v in values if v is not None), default=None),
            "n_measured": _n(values),
        }
    minimal = [r.repair_verified_minimal for r in records]
    out["minimality"] = {
        "verified_minimal": sum(1 for v in minimal if v is True),
        "verified_not_minimal": sum(1 for v in minimal if v is False),
        "unknown": sum(1 for v in minimal if v is None),
    }
    return out


def comparison_table(records: List[ExperimentRecord]) -> List[Dict[str, Any]]:
    """Method comparison: one row per method."""
    methods = sorted({r.method for r in records})
    rows = []
    for m in methods:
        row = _agg([r for r in records if r.method == m], METHOD_LABEL.get(m, m))
        row["method"] = m
        rows.append(row)
    return rows


def lambda_table(records: List[ExperimentRecord]) -> List[Dict[str, Any]]:
    """Lambda sweep: one row per (method, lambda) with a lambda.

    No monotonicity is assumed or asserted. The rows are reported in lambda
    order because that is how they read, not because the quantities are
    expected to move in one direction.
    """
    keyed = [r for r in records if r.lambda_value is not None]
    pairs = sorted({(r.method, r.lambda_value) for r in keyed})
    rows = []
    for method, lam in pairs:
        subset = [
            r for r in keyed if r.method == method and r.lambda_value == lam
        ]
        row = _agg(subset, f"{METHOD_LABEL.get(method, method)} @ lambda={lam}")
        row["method"] = method
        row["lambda_value"] = lam
        rows.append(row)
    return rows


def scale_table(records: List[ExperimentRecord]) -> List[Dict[str, Any]]:
    """Scale study: one row per (n_students, diagnosis granularity).

    Timeouts are kept. A granularity that times out at a given size is the
    finding, and removing those rows would turn a negative result into a
    missing one.
    """
    keys = sorted(
        {
            (r.n_students or -1, r.diagnosis_granularity or "?")
            for r in records
        }
    )
    rows = []
    for n_students, gran in keys:
        subset = [
            r
            for r in records
            if (r.n_students or -1) == n_students
            and (r.diagnosis_granularity or "?") == gran
        ]
        row = _agg(subset, f"{n_students} students / {gran}")
        row["n_students"] = None if n_students < 0 else n_students
        row["diagnosis_granularity"] = gran
        row["n_timeouts"] = sum(1 for r in subset if r.status == "timeout")
        rows.append(row)
    return rows


def instance_table(records: List[ExperimentRecord]) -> List[Dict[str, Any]]:
    seen: Dict[str, Dict[str, Any]] = {}
    for r in records:
        fp = r.instance_fingerprint or "unknown"
        if fp in seen:
            continue
        seen[fp] = {
            "fingerprint": fp,
            "instance_name": r.instance_name,
            "source": r.instance_source,
            "is_benchmark": r.instance_is_benchmark,
            "n_students": r.n_students,
            "n_courses": r.n_courses,
            "n_classes": r.n_classes,
            "n_rooms": r.n_rooms,
            "n_conflict_pairs": r.n_conflict_pairs,
            "induction_method": r.induction_method,
            "induction_parameter": r.induction_parameter,
            "induction_seed": r.induction_seed,
            "parse_warnings": r.parse_warnings,
            "generator_config": r.generator_config,
        }
    return [seen[k] for k in sorted(seen)]


def caveats(records: List[ExperimentRecord]) -> List[str]:
    """The qualifications that must appear wherever these numbers appear."""
    out: List[str] = []
    if not records:
        return ["no records"]
    if not any(r.instance_is_benchmark for r in records):
        out.append(
            "No record in this summary came from an ITC-2019 benchmark file. "
            "Nothing here is a benchmark result."
        )
    elif not all(r.instance_is_benchmark for r in records):
        out.append(
            "This summary mixes benchmark and synthetic instances; the "
            "instance table says which is which and aggregates across both "
            "should not be quoted as benchmark results."
        )
    if any(r.truncated for r in records):
        out.append(
            f"{sum(1 for r in records if r.truncated)} of {len(records)} "
            f"records were truncated by a time or candidate budget. Their "
            f"cardinalities are observed minima, not minima."
        )
    if any(r.repair_exhaustive is False for r in records):
        out.append(
            "Correction-set enumeration was not exhaustive for at least one "
            "record, so the candidate sets are subsets of the minimal "
            "correction sets."
        )
    n_timeout = sum(1 for r in records if r.status == "timeout")
    if n_timeout:
        out.append(
            f"{n_timeout} record(s) timed out. These are retained: a timeout "
            f"is a result about the method at that scale."
        )
    n_unrepaired = sum(1 for r in records if r.status == "infeasible_unrepaired")
    if n_unrepaired:
        out.append(
            f"{n_unrepaired} record(s) remained infeasible with no repair "
            f"found. These are retained for the same reason."
        )
    n_error = sum(1 for r in records if r.status == "error")
    if n_error:
        out.append(f"{n_error} record(s) raised an error; see error_message.")
    n_feasible = sum(1 for r in records if r.status == "feasible_no_repair_needed")
    if n_feasible:
        out.append(
            f"{n_feasible} record(s) found the instance feasible, so no repair "
            f"was required and diagnosis and repair columns are empty for them."
        )
    # If Z_eff never moves across lambda, PoER is zero because the efficiency
    # measure is insensitive to the repair, not because equity is free. Saying
    # so is the difference between a finding and a misreading.
    by_method: Dict[str, List[ExperimentRecord]] = {}
    for r in records:
        if r.lambda_value is not None and r.efficiency_value is not None:
            by_method.setdefault(r.method, []).append(r)
    for method, group in sorted(by_method.items()):
        effs = {r.efficiency_value for r in group}
        lams = {r.lambda_value for r in group}
        if len(lams) > 1 and len(effs) == 1:
            out.append(
                f"For {method}, the efficiency objective took the same value "
                f"({next(iter(effs))}) at every lambda. The price of equitable "
                f"repair is therefore zero because Z_eff is insensitive to "
                f"which repair was chosen on these instances -- time and room "
                f"penalties are unaffected by which demand or capacity "
                f"constraint is relaxed -- and not because equity came free."
            )
    if any(
        r.repair_verified_minimal is None and r.selected_cardinality
        for r in records
    ):
        out.append(
            "Some selected repairs were not minimality-checked. Their "
            "verified_minimal is null, meaning unknown, not false."
        )
    return out


def summarise(
    records: List[ExperimentRecord], run: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    # PoER is derived from the whole set, so it is (re)computed here. This is
    # the only place a summary writes to a record, and it writes only the two
    # PoER fields, which are a function of the other records present.
    attach_poer(records)
    return {
        "run": run or {},
        "n_records": len(records),
        "caveats": caveats(records),
        "instances": instance_table(records),
        "comparison": comparison_table(records),
        "lambda_sweep": lambda_table(records),
        "price_of_equitable_repair": poer_table(records),
        "scale": scale_table(records),
    }


# --- flat export -----------------------------------------------------------

_LIST_OR_DICT = (list, dict)


def write_csv(records: Iterable[ExperimentRecord], path: str) -> str:
    """One row per record, every field, structured values JSON-encoded.

    An empty cell means the value was not measured. It does not mean zero.
    """
    import json as _json

    records = list(records)
    fields = ExperimentRecord.field_names()
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in records:
            row = {}
            for k, v in r.as_dict().items():
                if v is None:
                    row[k] = ""
                elif isinstance(v, _LIST_OR_DICT):
                    row[k] = _json.dumps(v, sort_keys=True, default=str)
                else:
                    row[k] = v
            writer.writerow(row)
    return path
