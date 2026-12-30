import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from veritas.api import create_app, builtin_cases
from veritas.store import batches, runs, Store
from veritas.experiments import run_experiment, strict_cases

ROOT = Path(__file__).resolve().parents[1]
PG_URL = os.getenv("VERITAS_TEST_POSTGRES_URL")


@pytest.fixture
def url(tmp_path):
    return f"sqlite:///{tmp_path / 'veritas.db'}"


@pytest.fixture
def client(url):
    with TestClient(create_app(url)) as c:
        yield c


def test_health(client):
    assert client.get("/health").json() == {
        "status": "ok", "database": "sqlite", "version": "0.7.0"
    }


def test_packaged_cases_match_examples():
    assert builtin_cases() == json.loads((ROOT / "examples/cases.json").read_text())


def test_experiment_round_trip(client):
    response = client.post("/v1/experiments", json={"seed": 42, "repeats": 3})
    assert response.status_code == 201
    row = response.json()
    batch_id = row["batch_id"]
    assert row["summary"]["total"] == 48
    assert row["experiment"]["summary"]["false_negative"] == 0
    assert row["experiment"]["baseline"]["summary"]["false_negative"] == 6
    assert client.get(f"/v1/batches/{batch_id}").json() == row
    records, traces, report, manifest = run_experiment(strict_cases(builtin_cases()))
    assert row["experiment"] == manifest
    items = client.get(f"/v1/batches/{batch_id}/runs").json()["items"]
    assert [item["run_id"] for item in items] == [r["run_id"] for r in records]
    for record, trace, verdict in zip(records, traces, report["runs"]):
        saved = client.get(f"/v1/batches/{batch_id}/runs/{record['run_id']}").json()
        assert saved["record"] == record
        # Compare non-timing trace fields, because these are separate executions.
        expected = {**trace, "calls": [{k: v for k, v in c.items() if k != "duration_ns"} for c in trace["calls"]]}
        actual = {**saved["trace"], "calls": [{k: v for k, v in c.items() if k != "duration_ns"} for c in saved["trace"]["calls"]]}
        expected.pop("duration_ns")
        actual.pop("duration_ns")
        assert expected == actual
        assert saved["verdict"] == json.loads(json.dumps(verdict))
    fails = client.get(f"/v1/batches/{batch_id}/runs?status=fail&limit=3").json()["items"]
    assert len(fails) == 3 and all(r["status"] == "fail" for r in fails)
    next_page = client.get(f"/v1/batches/{batch_id}/runs?status=fail&limit=3&offset=3").json()["items"]
    assert len(next_page) == 3 and not ({r["run_id"] for r in fails} & {r["run_id"] for r in next_page})


def test_persistence_after_restart(url):
    with TestClient(create_app(url)) as client:
        demo = client.post("/v1/demo").json()
        assert demo["summary"]["pass"] == 2
    with TestClient(create_app(url)) as client:
        assert client.get(f"/v1/batches/{demo['batch_id']}").json() == demo
        assert client.get("/v1/batches").json()["items"][0]["batch_id"] == demo["batch_id"]
        assert client.get(f"/v1/batches/{demo['batch_id']}/runs").json()["items"][0]["run_id"] == "refund-correct"


def test_import_and_validation(client):
    payload = {"cases": builtin_cases(), "runs": json.loads((ROOT / "examples/runs.json").read_text())}
    response = client.post("/v1/evaluations", json=payload)
    assert response.status_code == 201
    batch_id = response.json()["batch_id"]
    data = client.get(f"/v1/batches/{batch_id}/runs/refund-correct").json()
    assert data["trace"] is None and data["verdict"]["status"] == "pass"
    assert response.json()["kind"] == "imported"
    payload["runs"][0]["case_id"] = "unknown"
    assert client.post("/v1/evaluations", json=payload).status_code == 422
    assert len(client.get("/v1/batches").json()["items"]) == 1


@pytest.mark.parametrize("payload", [{"repeats": 0}, {"repeats": True}, {"repeats": 101}, {"seed": "42"}, {"extra": 1}])
def test_bad_experiment(client, payload):
    assert client.post("/v1/experiments", json=payload).status_code == 422
    assert client.get("/v1/batches").json()["items"] == []


def test_missing_and_pagination(client):
    assert client.get(f"/v1/batches/{uuid4()}").status_code == 404
    assert client.get("/v1/batches/not-a-uuid").status_code == 422
    assert client.get("/v1/batches?limit=0").status_code == 422
    first = client.post("/v1/demo").json()
    second = client.post("/v1/demo").json()
    assert client.get("/v1/batches?limit=1").json()["items"][0]["batch_id"] == second["batch_id"]
    assert client.get("/v1/batches?limit=1&offset=1").json()["items"][0]["batch_id"] == first["batch_id"]
    assert client.get(f"/v1/batches/{first['batch_id']}/runs/nope").status_code == 404


def test_atomic_failure(url):
    store = Store(url)
    try:
        store.initialize()
        records, traces, report, manifest = run_experiment(builtin_cases(), repeats=1)
        @event.listens_for(store.engine, "before_cursor_execute")
        def fail_run_insert(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("INSERT INTO runs"):
                raise RuntimeError("injected database write failure")
        with pytest.raises(RuntimeError, match="injected"):
            store.save("experiment", builtin_cases(), records, traces, report, manifest)
        assert store.list_batches(25, 0) == []
    finally:
        store.close()


def test_postgresql_schema_compiles():
    schema = str(CreateTable(batches).compile(dialect=postgresql.dialect()))
    run_schema = str(CreateTable(runs).compile(dialect=postgresql.dialect()))
    assert "JSONB" in schema and "JSONB" in run_schema
    assert "FOREIGN KEY" in run_schema


@pytest.mark.skipif(not PG_URL, reason="set VERITAS_TEST_POSTGRES_URL for live PostgreSQL integration")
def test_live_postgresql():
    # Only writes new rows. Point at a dedicated test database.
    with TestClient(create_app(PG_URL)) as client:
        assert client.get("/health").json()["database"] == "postgresql"
        result = client.post("/v1/experiments", json={"seed": 42, "repeats": 1})
        assert result.status_code == 201
        batch = result.json()
        assert batch["summary"]["total"] == 16
        batch_id = batch["batch_id"]
    with TestClient(create_app(PG_URL)) as client:
        assert client.get(f"/v1/batches/{batch_id}").json() == batch
        rows = client.get(f"/v1/batches/{batch_id}/runs?status=fail").json()["items"]
        assert len(rows) == 12
        for row in rows:
            data = client.get(f"/v1/batches/{batch_id}/runs/{row['run_id']}").json()
            assert data["verdict"]["status"] == "fail"
            assert data["trace"]["run_id"] == row["run_id"]
