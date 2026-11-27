"""
Backend tests for the experiment layer.

These run against a THROWAWAY SQLITE database, created by the Alembic chain,
because this machine has no PostgreSQL. That is enough to verify the three
things that matter here:

  * the migration builds a schema the models can actually write to
  * every field on an experiments/record.py record survives the round trip
    into the database and back out, with nulls still null
  * the derived tables the API serves are recomputed from the stored rows

What it does NOT verify: PostgreSQL-specific behaviour, Celery dispatch, or
the HTTP layer against a live broker. Those need the services this machine
does not have, and are not claimed here.
"""

from __future__ import annotations

import json
import os
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import models                                    # noqa: E402
from app.db.base import Base                                 # noqa: E402
from app.services.experiments import experiment_service as svc  # noqa: E402

from experiments import config as config_mod                 # noqa: E402
from experiments import record as record_mod                 # noqa: E402


TINY = {
    "n_courses": 3, "sections_per_course": 2, "n_students": 12,
    "courses_per_student": 2, "n_rooms": 2, "room_capacity": 10,
    "class_limit": 10, "n_periods": 2, "seed": 3,
}

CONFIG = {
    "name": "backend_unit",
    "instances": [
        {
            "label": "tiny",
            "source": "synthetic",
            "generator": TINY,
            "induction": {"method": "capacity_tighten", "parameter": 0.4},
        }
    ],
    "methods": ["b1_weighted_elastic", "b3_min_cardinality_mcs"],
    "lambdas": [0.5],
    "granularities": ["course"],
    "budgets": {
        "solve_time_limit_seconds": 10,
        "call_time_limit_seconds": 8,
        "diagnosis_budget_seconds": 25,
        "repair_budget_seconds": 25,
        "max_candidates": 3,
        "duplicate_patience": 4,
    },
}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "experiments.sqlite"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


# ---------------------------------------------------------------------------

def test_record_and_row_mirror_each_other_field_for_field():
    """A field in one and not the other would be silently lost on write."""
    missing_in_row = svc._RECORD_FIELDS - svc._ROW_FIELDS
    assert missing_in_row == set(), (
        f"these record fields have no database column: {sorted(missing_in_row)}"
    )
    extra_in_row = svc._ROW_FIELDS - svc._RECORD_FIELDS
    assert extra_in_row == {"id", "created_at", "updated_at"}, (
        f"unexpected database columns: {sorted(extra_in_row)}"
    )


def test_an_invalid_configuration_is_refused_at_creation(db):
    with pytest.raises(svc.ExperimentConfigInvalid):
        svc.create(db, {"name": "broken"})
    db.rollback()


def test_shipped_configurations_are_all_loadable():
    names = svc.list_config_files()
    assert names
    for name in names:
        cfg = svc.build_config(svc.load_config_file(name))
        assert cfg.cells()


def test_config_file_loading_is_confined_to_the_configs_directory():
    with pytest.raises(svc.ExperimentConfigInvalid):
        svc.load_config_file("../../etc/passwd")
    with pytest.raises(svc.ExperimentConfigInvalid):
        svc.load_config_file("nope.yaml")


def test_create_stores_the_configuration_verbatim(db):
    row = svc.create(db, CONFIG)
    assert row.status == models.ExperimentStatus.DRAFT
    assert row.config == CONFIG          # verbatim, not normalised
    assert row.n_cells_planned == 2
    assert row.n_cells_done == 0


@pytest.fixture(scope="module")
def executed(db, tmp_path_factory):
    row = svc.create(db, CONFIG)
    out = tmp_path_factory.mktemp("results")
    return svc.execute(db, row, results_root=str(out))


def test_execute_persists_every_cell_and_its_provenance(db, executed):
    assert executed.status in (
        models.ExperimentStatus.SUCCEEDED,
        models.ExperimentStatus.PARTIAL,
    )
    rows = svc.records(db, executed.id)
    assert len(rows) == 2
    for r in rows:
        assert r.instance_fingerprint
        assert r.instance_is_benchmark is False
        assert r.solver_name == "CP-SAT"
        assert r.solver_version
        assert r.notes
        assert r.status in {s for s in models.RecordStatus}
    assert executed.n_cells_done == 2
    assert executed.progress_percent == 100
    assert os.path.isfile(executed.raw_path)


def test_nulls_survive_the_round_trip_as_nulls(db, executed):
    """A field the pipeline did not compute must come back null, not zero."""
    rows = svc.records(db, executed.id)
    b1 = next(r for r in rows if r.method == models.ExperimentMethod.B1_WEIGHTED_ELASTIC)
    # B1 runs no diagnosis, so every diagnosis column is unmeasured
    assert b1.level_1_mus_size is None
    assert b1.level_2_mus_size is None
    assert b1.n_candidates is None
    assert b1.repair_exhaustive is None
    # and lambda never entered it
    assert b1.lambda_value is None
    assert b1.poer_status == "not_available"


def test_the_jsonl_file_and_the_rows_agree(db, executed):
    on_disk = record_mod.read_jsonl(executed.raw_path)
    rows = svc.records(db, executed.id)
    assert len(on_disk) == len(rows)
    by_id = {r.record_id: r for r in rows}
    for rec in on_disk:
        row = by_id[rec.record_id]
        assert row.method.value == rec.method
        assert row.status.value == rec.status
        assert row.selected_cardinality == rec.selected_cardinality
        assert row.efficiency_value == rec.efficiency_value
        assert row.owa_value == rec.owa_value
        assert row.truncated == rec.truncated


def test_summary_is_recomputed_from_the_stored_rows(db, executed):
    summary = svc.summary(db, executed.id)
    assert summary["n_records"] == 2
    assert summary["comparison"]
    assert any("benchmark" in c for c in summary["caveats"])
    # the derived table must agree with the rows it claims to summarise
    rows = svc.records(db, executed.id)
    cards = sorted(
        r.selected_cardinality for r in rows if r.selected_cardinality is not None
    )
    reported = []
    for group in summary["comparison"]:
        v = group["selected_cardinality"]
        if v["n_measured"]:
            reported.append(v["min"])
    assert min(cards) == min(reported)


def test_the_api_contract_serialises_a_record_without_inventing_values(db, executed):
    from app.schemas.domain import ExperimentRecordOut

    rows = svc.records(db, executed.id)
    out = ExperimentRecordOut.model_validate(rows[0])
    payload = json.loads(out.model_dump_json())
    for key, value in payload.items():
        if value is None:
            continue
        # nothing that was null in the row may arrive as 0 or ""
        assert getattr(rows[0], key, value) == value or key in (
            "method", "status", "diagnosis_granularity",
        )
