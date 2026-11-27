"""
Does the API accept an official ITC-2019 file?

The official files open with a UTF-8 BOM and the competition DOCTYPE, and the
previous blanket DOCTYPE refusal in parse_string rejected all 36 of them at the
upload boundary. These tests pin the three steps the fix is supposed to make
work: upload, store, reparse.

WHAT THIS RUNS AGAINST, STATED PLAINLY
--------------------------------------
A throwaway SQLite file, with get_db overridden. This machine has no
PostgreSQL and no Redis (both confirmed refused on 127.0.0.1), so the real
deployment target is NOT what is exercised here. What IS exercised is the real
code path: the same route function, the same instance_adapter.import_xml, the
same load_solver_instance. PostgreSQL-specific behaviour remains unverified and
is not claimed.

Skipped, rather than silently passing, when the official files are absent.
"""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# so the module imports whether pytest is run from backend/ or the repo root,
# matching how test_experiments_api.py does it
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import models                                   # noqa: E402
from app.db.base import Base                              # noqa: E402
from app.db.session import get_db                          # noqa: E402
from app.main import app                                   # noqa: E402
from app.services.solver import instance_adapter           # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(REPO, "data", "itc2019")
# the smallest official instance, so the test stays quick
OFFICIAL = os.path.join(DATA, "wbg-fal10.xml")

pytestmark = pytest.mark.skipif(
    not os.path.isfile(OFFICIAL),
    reason="official ITC-2019 files are not present in data/itc2019",
)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "upload.sqlite"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def _db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


def test_the_official_file_really_does_carry_a_bom_and_a_doctype():
    """If this ever fails, the premise of the fix has changed."""
    with open(OFFICIAL, "rb") as fh:
        head = fh.read(300).decode("utf-8")
    assert head.startswith("﻿")
    assert "<!DOCTYPE problem PUBLIC" in head
    assert "[" not in head.split(">")[1]          # no internal subset


def test_upload_store_and_reparse_an_official_instance(client):
    with open(OFFICIAL, "rb") as fh:
        payload = fh.read()

    # 1. upload
    response = client.post(
        "/api/v1/instances",
        files={"file": ("wbg-fal10.xml", payload, "application/xml")},
        data={"name": "wbg-fal10"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["summary"]["classes"] == 150
    assert body["summary"]["students"] == 19
    assert body["parse_warnings"] == []

    # 2. stored
    instance_id = body["instance_id"]
    detail = client.get(f"/api/v1/instances/{instance_id}")
    assert detail.status_code == 200
    assert detail.json()["n_classes"] == 150

    # 3. reparsed from the stored bytes
    for db in app.dependency_overrides[get_db]():
        row = db.get(models.Instance, instance_id)
        assert row.raw_xml, "the uploaded XML was not stored"
        inst = instance_adapter.load_solver_instance(row)
        assert len(inst.classes) == 150
        assert len(inst.students) == 19
        break


def test_an_entity_declaration_is_still_rejected_at_the_upload_boundary(client):
    """The guard has to hold at the API edge, not only in the solver."""
    bomb = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE problem [<!ENTITY a "xxxxxxxxxx">'
        '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>\n'
        '<problem name="x" nrDays="5" nrWeeks="1" slotsPerDay="288">'
        '<rooms/><courses/><distributions/><students/></problem>'
    ).encode("utf-8")
    response = client.post(
        "/api/v1/instances",
        files={"file": ("bomb.xml", bomb, "application/xml")},
        data={"name": "bomb"},
    )
    assert response.status_code == 422
    assert "ENTITY" in response.json()["detail"]
