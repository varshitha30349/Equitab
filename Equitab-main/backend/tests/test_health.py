"""Health endpoint tests.

/health must answer without touching any dependency, so these pass even when
Postgres and Redis are absent.
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_identifies_service():
    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["service"] == "EQUITAB"


def test_health_is_ok_without_dependencies():
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["service"] == "EQUITAB"
    assert "timestamp" in body


def test_ready_reports_each_dependency_separately():
    r = client.get("/api/v1/ready")
    assert r.status_code == 200
    names = {d["name"] for d in r.json()["dependencies"]}
    assert names == {"postgresql", "redis", "ortools-cpsat"}


def test_openapi_schema_builds():
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/api/v1/dashboard" in r.json()["paths"]
