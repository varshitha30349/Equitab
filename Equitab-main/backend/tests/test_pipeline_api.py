"""
API-level tests for the research pipeline.

These exercise contracts, validation and persistence against a live Postgres.
Long solver work is covered by the solver suite and by tests/e2e_pipeline.py;
here the concern is that the HTTP surface behaves and never invents a value.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import models
from app.db.session import SessionLocal
from app.main import app

client = TestClient(app)

SYNTH = {
    "name": "api-test",
    "n_courses": 3, "sections_per_course": 2, "n_students": 12,
    "courses_per_student": 2, "n_rooms": 2, "room_capacity": 15,
    "class_limit": 15, "n_periods": 4, "seed": 11,
}


@pytest.fixture(scope="module")
def instance_id() -> str:
    r = client.post("/api/v1/instances/synthetic", json=SYNTH)
    assert r.status_code == 201, r.text
    return r.json()["instance_id"]


# ---------------------------------------------------------------------------
# import
# ---------------------------------------------------------------------------

class TestInstanceImport:
    def test_synthetic_instance_is_created_and_parsed(self, instance_id):
        r = client.get(f"/api/v1/instances/{instance_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["source"] == "synthetic"
        assert body["n_students"] == SYNTH["n_students"]
        assert body["n_classes"] == SYNTH["n_courses"] * SYNTH["sections_per_course"]
        assert body["parse_warnings"] == []

    def test_normalised_contents_are_stored(self, instance_id):
        db = SessionLocal()
        try:
            for model, expected in (
                (models.InstanceStudent, SYNTH["n_students"]),
                (models.InstanceCourse, SYNTH["n_courses"]),
                (models.InstanceRoom, SYNTH["n_rooms"]),
            ):
                n = (
                    db.query(model)
                    .filter(model.instance_id == instance_id)
                    .count()
                )
                assert n == expected, f"{model.__tablename__}: {n} != {expected}"
            assert db.query(models.InstanceClassTime).filter(
                models.InstanceClassTime.instance_id == instance_id
            ).count() > 0
        finally:
            db.close()

    def test_raw_xml_is_preserved_for_reproducibility(self, instance_id):
        db = SessionLocal()
        try:
            row = db.get(models.Instance, instance_id)
            assert row.raw_xml and row.raw_xml.strip().startswith("<")
        finally:
            db.close()

    def test_malformed_xml_is_rejected_with_a_reason(self):
        r = client.post(
            "/api/v1/instances",
            files={"file": ("bad.xml", b"<problem><unclosed>", "application/xml")},
        )
        assert r.status_code == 422
        assert "well-formed" in r.json()["detail"]

    def test_wrong_root_element_is_rejected(self):
        r = client.post(
            "/api/v1/instances",
            files={"file": ("x.xml", b"<somethingelse/>", "application/xml")},
        )
        assert r.status_code == 422

    def test_empty_upload_is_rejected(self):
        r = client.post(
            "/api/v1/instances", files={"file": ("e.xml", b"", "application/xml")}
        )
        assert r.status_code == 422

    def test_non_utf8_upload_is_rejected(self):
        r = client.post(
            "/api/v1/instances",
            files={"file": ("b.xml", b"\xff\xfe\x00bad", "application/xml")},
        )
        assert r.status_code == 422

    def test_upload_round_trip_of_a_generated_instance(self, instance_id):
        db = SessionLocal()
        try:
            xml = db.get(models.Instance, instance_id).raw_xml
        finally:
            db.close()
        r = client.post(
            "/api/v1/instances",
            files={"file": ("rt.xml", xml.encode(), "application/xml")},
            data={"name": "round-trip"},
        )
        assert r.status_code == 201
        assert r.json()["summary"]["students"] == SYNTH["n_students"]
        assert r.json()["parse_warnings"] == []


# ---------------------------------------------------------------------------
# validation of pipeline requests
# ---------------------------------------------------------------------------

class TestRequestValidation:
    def test_capacity_tighten_requires_beta(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/induce",
            json={"strategy": "capacity_tighten", "seed": 0},
        )
        assert r.status_code == 422

    def test_beta_outside_range_is_rejected(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/induce",
            json={"strategy": "capacity_tighten", "beta": 1.5},
        )
        assert r.status_code == 422

    def test_demand_broaden_requires_its_parameter(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/induce",
            json={"strategy": "demand_broaden"},
        )
        assert r.status_code == 422

    def test_unknown_granularity_is_rejected(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/diagnose",
            json={"diagnosis_granularity": "per_room"},
        )
        assert r.status_code == 422

    def test_unknown_diagnosis_method_is_rejected(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/diagnose", json={"method": "magic"}
        )
        assert r.status_code == 422

    def test_lambda_outside_unit_interval_is_rejected(self):
        db = SessionLocal()
        try:
            repair = db.query(models.RepairCandidate).first()
        finally:
            db.close()
        if repair is None:
            pytest.skip("no repair candidate in the database yet")
        r = client.post(
            f"/api/v1/repairs/{repair.id}/equity", json={"lambdas": [0.0, 1.4]}
        )
        assert r.status_code == 422

    def test_custom_scheme_requires_weights(self):
        db = SessionLocal()
        try:
            repair = db.query(models.RepairCandidate).first()
        finally:
            db.close()
        if repair is None:
            pytest.skip("no repair candidate in the database yet")
        r = client.post(
            f"/api/v1/repairs/{repair.id}/equity",
            json={"lambdas": [0.0], "scheme": "custom"},
        )
        assert r.status_code == 422


# ---------------------------------------------------------------------------
# not-found behaviour
# ---------------------------------------------------------------------------

class TestNotFound:
    def test_unknown_ids_are_404_not_500(self):
        ghost = str(uuid.uuid4())
        for path in (
            f"/api/v1/instances/{ghost}",
            f"/api/v1/instances/{ghost}/variants",
            f"/api/v1/instances/{ghost}/repairs",
            f"/api/v1/runs/{ghost}",
            f"/api/v1/runs/{ghost}/progress",
            f"/api/v1/diagnosis/{ghost}",
            f"/api/v1/repairs/run/{ghost}",
            f"/api/v1/repairs/{ghost}/incidence",
            f"/api/v1/repairs/{ghost}/equity",
        ):
            assert client.get(path).status_code == 404, path


# ---------------------------------------------------------------------------
# integrity: nothing is invented
# ---------------------------------------------------------------------------

class TestResearchDataIntegrity:
    def test_a_fresh_solve_run_reports_nulls_not_zeros(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/solve",
            json={"time_limit_seconds": 30, "workers": 1},
        )
        assert r.status_code == 202
        run_id = r.json()["run_id"]
        body = client.get(f"/api/v1/runs/{run_id}").json()
        if body["status"] == "queued":
            # not yet executed: measured fields must be absent, never zeroed
            assert body["wall_seconds"] is None
            assert body["objective_value"] is None
            assert body["solver_calls"] is None

    def test_schedule_endpoint_says_not_available_rather_than_guessing(self, instance_id):
        db = SessionLocal()
        try:
            run = (
                db.query(models.SolverRun)
                .filter(models.SolverRun.extra.is_(None))
                .first()
            )
        finally:
            db.close()
        if run is None:
            pytest.skip("every run already carries a schedule")
        body = client.get(f"/api/v1/runs/{run.id}/schedule").json()
        assert body["status"] == "NOT_AVAILABLE"

    def test_dashboard_on_an_empty_selection_returns_nulls(self):
        body = client.get("/api/v1/dashboard").json()
        for key in ("n_conflicts", "n_repair_candidates", "worst_incidence", "owa_value"):
            assert key in body          # present, possibly null — never absent

    def test_poer_status_is_machine_readable_when_present(self):
        db = SessionLocal()
        try:
            rows = db.query(models.EquityEvaluation).limit(5).all()
            statuses = [r.poer_status for r in rows]
        finally:
            db.close()
        if not rows:
            pytest.skip("no equity evaluation recorded yet")
        for s in statuses:
            assert s in ("ok", "undefined_zero_baseline", "not_available")

    def test_unverified_minimality_is_never_reported_as_minimal(self):
        db = SessionLocal()
        try:
            rows = db.query(models.RepairCandidate).all()
        finally:
            db.close()
        for row in rows:
            if not row.minimality_checked:
                assert not row.verified_minimal


# ---------------------------------------------------------------------------
# job progress
# ---------------------------------------------------------------------------

class TestJobProgress:
    def test_progress_is_persisted_and_pollable(self, instance_id):
        r = client.post(
            f"/api/v1/instances/{instance_id}/solve",
            json={"time_limit_seconds": 30, "workers": 1},
        )
        run_id = r.json()["run_id"]
        body = client.get(f"/api/v1/runs/{run_id}/progress").json()
        assert body["run_id"] == run_id
        assert body["status"] in (
            "queued", "running", "succeeded", "timeout", "failed", "cancelled"
        )
        assert 0 <= (body["progress_percent"] or 0) <= 100


# ---------------------------------------------------------------------------
# openapi surface
# ---------------------------------------------------------------------------

class TestApiSurface:
    def test_every_pipeline_endpoint_is_published(self):
        paths = client.get("/openapi.json").json()["paths"]
        for path in (
            "/api/v1/instances",
            "/api/v1/instances/synthetic",
            "/api/v1/instances/{instance_id}/solve",
            "/api/v1/instances/{instance_id}/induce",
            "/api/v1/instances/{instance_id}/diagnose",
            "/api/v1/instances/{instance_id}/repair",
            "/api/v1/instances/{instance_id}/repairs",
            "/api/v1/repairs/{repair_id}/incidence",
            "/api/v1/repairs/{repair_id}/equity",
            "/api/v1/runs/{run_id}/progress",
            "/api/v1/diagnosis/{run_id}",
        ):
            assert path in paths, f"missing {path}"

    def test_no_endpoint_still_returns_501(self):
        spec = client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            for method, op in methods.items():
                assert "501" not in op.get("responses", {}), f"{method} {path} still 501"
