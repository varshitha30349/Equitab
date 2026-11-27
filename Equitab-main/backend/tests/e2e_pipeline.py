"""
End-to-end drive of the EQUITAB pipeline against the running API and worker.

Not a unit test: it exercises the real stack — HTTP, Postgres, Redis, Celery
and CP-SAT — and prints what was actually computed at each stage.

Run with the API on :8000 and a Celery worker attached.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any, Dict, Optional

import httpx

BASE = "http://127.0.0.1:8000/api/v1"
client = httpx.Client(base_url=BASE, timeout=120.0)


def step(label: str) -> None:
    print(f"\n{'=' * 64}\n{label}\n{'=' * 64}")


def show(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str)[:1800])


def wait_for_run(run_id: str, timeout: float = 900.0) -> Dict[str, Any]:
    """Poll until the run leaves QUEUED/RUNNING. Progress is persisted, so this
    is ordinary polling, not a socket."""
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        r = client.get(f"/runs/{run_id}/progress")
        r.raise_for_status()
        body = r.json()
        marker = f"{body['status']}:{body.get('progress_stage')}"
        if marker != last:
            print(f"   -> {body['status']:<10} {body.get('progress_stage'):<34} "
                  f"{body.get('progress_percent')}%")
            last = marker
        if body["status"] not in ("queued", "running"):
            return body
        time.sleep(2)
    raise TimeoutError(f"run {run_id} did not finish within {timeout}s")


def main() -> int:
    # ---------------------------------------------------------------- 1
    step("1. Create a deterministic synthetic instance (parse + validate + store)")
    r = client.post("/instances/synthetic", json={
        "name": "e2e-pipeline",
        "n_courses": 4, "sections_per_course": 2, "n_students": 20,
        "courses_per_student": 2, "n_rooms": 3, "room_capacity": 20,
        "class_limit": 20, "n_periods": 5, "seed": 7,
    })
    r.raise_for_status()
    created = r.json()
    instance_id = created["instance_id"]
    show(created)
    assert created["parse_warnings"] == [], "schema warnings on a generated instance"

    step("1b. Malformed upload must be rejected, not silently accepted")
    bad = client.post(
        "/instances",
        files={"file": ("bad.xml", b"<problem><unclosed>", "application/xml")},
    )
    print(f"   status={bad.status_code}  detail={bad.json().get('detail')}")
    assert bad.status_code == 422

    # ---------------------------------------------------------------- 2
    step("2. Baseline solve")
    r = client.post(f"/instances/{instance_id}/solve",
                    json={"time_limit_seconds": 60, "workers": 2})
    r.raise_for_status()
    run_id = r.json()["run_id"]
    result = wait_for_run(run_id)
    run = client.get(f"/runs/{run_id}").json()
    print(f"   status={run['status']}  objective={run['objective_value']}  "
          f"vars={run['model_variables']}  cons={run['model_constraints']}  "
          f"seconds={run['wall_seconds']:.2f}")
    sched = client.get(f"/runs/{run_id}/schedule").json()
    print(f"   schedule: {sched.get('n_classes')} classes, "
          f"efficiency={sched.get('efficiency')}")

    # ---------------------------------------------------------------- 3
    step("3. Induce infeasibility (explicit parameters)")
    variant_id: Optional[str] = None
    for beta in (0.55, 0.45, 0.35, 0.25):
        r = client.post(f"/instances/{instance_id}/induce", json={
            "strategy": "capacity_tighten", "beta": beta, "seed": 0,
            "time_limit_seconds": 60,
        })
        r.raise_for_status()
        task_id = r.json()["task_id"]
        print(f"   beta={beta} queued as {task_id}")
        # the task creates the variant, so poll the instance's variants
        deadline = time.time() + 180
        found = None
        while time.time() < deadline:
            variants = client.get(f"/instances/{instance_id}/variants").json()
            for v in variants:
                if v["induction_parameter"] == beta and v["feasibility"] != "unknown":
                    found = v
                    break
            if found:
                break
            time.sleep(2)
        if found is None:
            print(f"   beta={beta}: variant never resolved")
            continue
        print(f"   beta={beta} -> {found['feasibility']}")
        if found["feasibility"] == "infeasible":
            variant_id = found["id"]
            break

    if variant_id is None:
        print("!! no infeasible variant produced; cannot continue")
        return 1

    # ---------------------------------------------------------------- 4
    step("4. Two-level diagnosis")
    r = client.post(f"/instances/{instance_id}/diagnose", json={
        "variant_id": variant_id,
        "diagnosis_granularity": "two_level",
        "method": "deletion",
        "call_time_limit_seconds": 30,
        "budget_seconds": 600,
    })
    r.raise_for_status()
    diag_run = r.json()["run_id"]
    wait_for_run(diag_run)
    summary = client.get(f"/diagnosis/{diag_run}").json()
    print(f"   status={summary['status']}")
    print(f"   level 1: {summary['level_1_mus_size']} constraints in "
          f"{summary['level_1_runtime']:.2f}s")
    if summary["level_2_runtime"] is not None:
        print(f"   level 2: {summary['level_2_mus_size']} constraints in "
              f"{summary['level_2_runtime']:.2f}s")
    print(f"   implicated courses: {summary['implicated_courses']}")
    print(f"   solver calls: {summary['solver_calls']}")
    for c in summary["conflicts"]:
        print(f"\n   --- conflict (level {c['level']}): core {c['core_size']} "
              f"-> MUS {c['mus_size']} ---")
        for m in c["members"][:6]:
            print(f"     * {m['description']}")
        if len(c["members"]) > 6:
            print(f"     ... and {len(c['members']) - 6} more")

    # ---------------------------------------------------------------- 5
    step("5. Repair generation (minimal correction sets)")
    r = client.post(f"/instances/{instance_id}/repair", json={
        "variant_id": variant_id, "granularity": "course",
        "max_candidates": 2, "budget_seconds": 600,
        "call_time_limit_seconds": 30,
    })
    r.raise_for_status()
    repair_run = r.json()["run_id"]
    wait_for_run(repair_run)
    gen = client.get(f"/repairs/run/{repair_run}").json()
    print(f"   status={gen['status']}  candidates={len(gen['candidates'])}")
    print(f"   exhaustive={gen['exhaustive']}  stop_reason={gen['stop_reason']}")
    for cand in gen["candidates"]:
        print(f"\n   --- repair #{cand['ordinal']} ---")
        print(f"     cardinality        : {cand['cardinality']}")
        print(f"     feasible (verified): {cand['verified_feasible']}")
        print(f"     minimality checked : {cand['minimality_checked']}")
        print(f"     minimal (verified) : {cand['verified_minimal']}")
        print(f"     necessary/redundant: {cand['necessary_count']}/{cand['redundant_count']}")
        print(f"     repair cost Z_eff  : {cand['repair_cost']}")
        print(f"     cost components    : {cand['cost_components']}")
        for m in cand["members"]:
            print(f"       * {m['description']}")

    if not gen["candidates"]:
        print("!! no repair candidate generated; cannot continue")
        return 1
    repair_id = gen["candidates"][0]["id"]

    # ---------------------------------------------------------------- 6
    step("6. Incidence + equity (OWA, lambda objective, PoER)")
    r = client.post(f"/repairs/{repair_id}/equity", json={
        "lambdas": [0.0, 0.25, 0.5, 0.75, 1.0],
        "scheme": "decreasing",
        "attribution_constants": {
            "theta_limit": 1.0, "theta_room_capacity": 1.0,
            "theta_availability": 1.0, "theta_demand": 1.0,
        },
    })
    r.raise_for_status()
    time.sleep(3)
    deadline = time.time() + 300
    evals = []
    while time.time() < deadline:
        evals = client.get(f"/repairs/{repair_id}/equity").json()
        if evals:
            break
        time.sleep(3)

    incidence = client.get(f"/repairs/{repair_id}/incidence").json()
    affected = [i for i in incidence if i["burden"] > 0]
    print(f"   incidence rows: {len(incidence)} students, {len(affected)} bearing burden")
    for i in affected[:5]:
        print(f"     {i['student_ref']}: {i['burden']:.4f}  {i['breakdown']}")

    print(f"\n   equity evaluations: {len(evals)}")
    print(f"   {'lambda':>7} {'Z_eff':>10} {'OWA':>10} {'combined':>10} "
          f"{'worst':>8} {'gini':>7}  PoER")
    for e in evals:
        poer = e["price_of_equitable_repair"]
        poer_s = f"{poer:.4f}" if poer is not None else e["poer_status"]
        print(f"   {e['lambda_value']:>7.2f} {e['efficiency_value']:>10.3f} "
              f"{e['owa_value']:>10.4f} {e['combined_value']:>10.4f} "
              f"{e['worst_case_incidence']:>8.3f} {e['gini']:>7.3f}  {poer_s}")

    assert evals, "no equity evaluation recorded"
    assert len(incidence) > 0, "no incidence recorded"

    # ---------------------------------------------------------------- 7
    step("7. Dashboard aggregation")
    dash = client.get("/dashboard").json()
    print(f"   instance={dash['instance']['name']}  feasibility={dash['feasibility']}")
    print(f"   conflicts={dash['n_conflicts']}  repairs={dash['n_repair_candidates']}")
    print(f"   worst_incidence={dash['worst_incidence']}  owa={dash['owa_value']}")
    print(f"   families={dash['conflict_family_distribution']}")
    print(f"   solver_seconds={dash['solver_seconds']}")

    print("\n" + "=" * 64)
    print("END-TO-END PIPELINE COMPLETED WITH REAL COMPUTED DATA")
    print("=" * 64)
    return 0


if __name__ == "__main__":
    sys.exit(main())
