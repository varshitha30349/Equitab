"""Integrity checks for a benchmark batch's raw records.

Run this on the execution host after every chunk. It is the Phase 4B section-14
checklist as code, so the checks are the same ones every time and are not
re-remembered by hand:

    python -m experiments.check_batch_integrity results/raw/<file>.jsonl ...

Exit status is 0 when every check passes and 1 when any fails, so it can gate a
batch script. It reads records and writes nothing: it cannot repair a result,
and a failing check means STOP and investigate, not re-run until green.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List

EXPECTED_METHODS = {
    "b1_weighted_elastic",
    "b2_solver_default",
    "b3_min_cardinality_mcs",
    "b4_two_stage",
    "proposed_mcs_owa",
}

MODELED_SUBSET = "ITC-2019 instances under the EQUITAB modeled constraint subset"

EQUITY_FIELDS = (
    "total_incidence", "worst_incidence", "mean_incidence", "theta_1",
    "gini", "owa_value", "affected_students", "incidence_vector_sha256",
)

COUNT_FIELDS = (
    "model_variables", "model_constraints", "overlap_constraints",
    "n_relaxables", "n_students", "n_classes", "n_rooms", "n_courses",
    "n_distributions", "core_size", "n_candidates", "selected_cardinality",
)

TIME_FIELDS = (
    "wall_seconds", "diagnosis_seconds", "repair_seconds",
    "level_1_seconds", "level_2_seconds", "build_seconds", "solve_seconds",
)


def load(paths: List[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for p in paths:
        with open(p, "r", encoding="utf-8") as fh:
            for i, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise SystemExit(f"{p}:{i}: not valid JSON: {exc}")
    return rows


def run_checks(rows: List[Dict[str, Any]]) -> List[str]:
    failures: List[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"  {name:58s} {'PASS' if ok else 'FAIL'} {detail}")
        if not ok:
            failures.append(name)

    ids = [r.get("record_id") for r in rows]
    check("1  no duplicate record ids", len(set(ids)) == len(ids))
    check("2  every record carries a sha256",
          all(r.get("instance_fingerprint") for r in rows))
    bad_enc = {r.get("overlap_encoding") for r in rows} - {"hybrid"}
    check("3  encoding is hybrid on every row", not bad_enc, f"{sorted(bad_enc)}")
    check("4  benchmark and population labels present",
          all(r.get("benchmark") and r.get("benchmark_population") for r in rows))

    # a zero-student row must carry NULL equity, never zero
    zero_rows = [r for r in rows if r.get("equity_applicable") is False]
    offenders = [
        (r.get("instance_name"), f)
        for r in zero_rows for f in EQUITY_FIELDS
        if r.get(f) is not None
    ]
    check("5  no zero substituted for N/A equity", not offenders,
          f"{offenders[:4]}" if offenders else f"({len(zero_rows)} N/A rows)")

    check("6  no exhaustive claim on a truncated enumeration",
          all(not (r.get("truncated")
                   and str(r.get("selection_basis", "")).startswith("best_of_exhaustive"))
              for r in rows))
    check("7  no proven-minimum label",
          all(r.get("selection_basis") != "proven_minimum_cardinality" for r in rows))
    check("8  no OPTIMAL solution status on a timed-out row",
          all(not (r.get("timed_out") and r.get("solution_status") == "OPTIMAL")
              for r in rows))

    neg_t = [(r.get("instance_name"), f, r.get(f)) for r in rows for f in TIME_FIELDS
             if isinstance(r.get(f), (int, float)) and r[f] < 0]
    check("9  no negative timings", not neg_t, f"{neg_t[:3]}")
    neg_c = [(r.get("instance_name"), f, r.get(f)) for r in rows for f in COUNT_FIELDS
             if isinstance(r.get(f), (int, float)) and r[f] < 0]
    check("10 no negative counts", not neg_c, f"{neg_c[:3]}")

    impossible = [
        r.get("instance_name") for r in rows
        if isinstance(r.get("model_constraints"), int)
        and isinstance(r.get("overlap_constraints"), int)
        and r["overlap_constraints"] > r["model_constraints"]
    ]
    check("11 overlap constraints never exceed total constraints", not impossible,
          f"{impossible[:3]}")

    per_instance = {}
    for r in rows:
        per_instance.setdefault(r.get("instance_name"), set()).add(r.get("method"))
    incomplete = {k: sorted(EXPECTED_METHODS - v)
                  for k, v in per_instance.items() if EXPECTED_METHODS - v}
    check("12 all five methods present for every instance", not incomplete,
          f"{list(incomplete.items())[:3]}")

    check("13 modeled-subset statement on every row",
          all(r.get("modeled_subset") == MODELED_SUBSET for r in rows))
    check("14 unsupported features recorded on every row",
          all(r.get("unsupported_features") for r in rows))
    check("15 commit hash on every row", all(r.get("commit_hash") for r in rows))

    # induced rows must show both sides of the induction
    induced = [r for r in rows if r.get("induction_method") not in (None, "none")]
    check("16 induced rows record beta and the post-induction status",
          all(r.get("induction_beta") is not None
              and r.get("post_induction_status") for r in induced),
          f"({len(induced)} induced rows)")
    betas = {r.get("induction_beta") for r in induced}
    check("17 one pre-registered beta across the batch", len(betas) <= 1,
          f"{sorted(b for b in betas if b is not None)}")

    # a two-level row must not be silently a course-level one
    two = [r for r in rows if r.get("diagnosis_granularity") == "two_level"]
    check("18 two-level rows state whether level 2 was reached",
          all(r.get("diagnosis_level2_reached") is not None
              for r in two if r.get("diagnosis_status")),
          f"({len(two)} two-level rows)")
    mixed = {r.get("diagnosis_granularity") for r in rows}
    check("19 one diagnosis granularity per results file", len(mixed) <= 1,
          f"{sorted(g for g in mixed if g)}")

    check("20 no row claims a clean commit while flagged dirty",
          all(not any("uncommitted changes to TRACKED" in n
                      for n in (r.get("notes") or []))
              for r in rows),
          "(a failure here means the batch ran from a dirty tree)")
    return failures


def main(argv: List[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    rows = load(argv)
    print(f"records: {len(rows)} from {len(argv)} file(s)")
    print(f"instances: {len({r.get('instance_name') for r in rows})}")
    print(f"methods: {sorted({r.get('method') for r in rows})}")
    print(f"statuses: {sorted({r.get('status') for r in rows})}")
    print()
    failures = run_checks(rows)
    print()
    if failures:
        print(f"FAILED: {len(failures)} check(s): {failures}")
        print("STOP and investigate. Do not re-run until green.")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
