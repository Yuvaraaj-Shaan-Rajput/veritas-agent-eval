"""Local development API. Bind to loopback; no authentication yet."""
import json
import os
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from threading import Lock
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from . import __version__
from .contracts import ContractError, parse_cases, parse_runs
from .demo import execute_demo
from .engine import evaluate_batch
from .experiments import run_experiment, strict_cases
from .store import Store
from .live import OllamaClient, ProviderError, execute_live


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    seed: int = Field(default=42, ge=-(2**63), le=2**63 - 1)
    repeats: int = Field(default=3, ge=1, le=100)


class LiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: Literal["qwen3:8b", "qwen3:4b"] = "qwen3:8b"
    seed: int = Field(default=42, ge=0, le=2**31 - 2)
    repeats: int = Field(default=1, ge=1, le=3)
    mode: Literal["clean", "transient-error", "both"] = "clean"
    num_predict: Literal[512, 1024, 2048] = 512
    parsing: Literal["strict", "think-suffix"] = "strict"


class EvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cases: list[dict[str, Any]] = Field(min_length=1, max_length=1000)
    runs: list[dict[str, Any]] = Field(min_length=1, max_length=2000)
    traces: list[dict[str, Any]] | None = Field(default=None, max_length=2000)


Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


def builtin_cases():
    return json.loads(files("veritas").joinpath("data", "cases.json").read_text(encoding="utf-8"))


def create_app(database_url: str | None = None, live_client_factory=None):
    live_lock = Lock()
    @asynccontextmanager
    async def lifespan(app):
        url = database_url or os.getenv("VERITAS_DATABASE_URL", "sqlite:///veritas.db")
        store = Store(url)
        try:
            store.initialize()
            app.state.store = store
            yield
        finally:
            store.close()

    app = FastAPI(title="Veritas Agent Evaluation", version=__version__, lifespan=lifespan)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=503, content={"detail": "Database operation failed"})

    def store(request):
        return request.app.state.store

    def require_batch(request, batch_id):
        obj = store(request).get_batch(str(batch_id))
        if obj is None:
            raise HTTPException(404, "Batch not found")
        return obj

    web = Path(__file__).with_name("web")
    app.mount("/assets", StaticFiles(directory=web), name="dashboard-assets")

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(web / "index.html", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/health")
    def health(request: Request):
        store(request).health()
        return {"status": "ok", "database": store(request).engine.dialect.name, "version": __version__}

    @app.post("/v1/demo", status_code=201)
    def demo(request: Request):
        cases = builtin_cases()
        records, traces = execute_demo()
        report = evaluate_batch(parse_cases(cases), parse_runs(records))
        return store(request).save("demo", cases, records, traces, report)

    @app.post("/v1/experiments", status_code=201)
    def experiment(payload: ExperimentRequest, request: Request):
        cases = strict_cases(builtin_cases())
        records, traces, report, manifest = run_experiment(cases, payload.seed, payload.repeats)
        return store(request).save("experiment", cases, records, traces, report, manifest)

    @app.post("/v1/live", status_code=201)
    def live(payload: LiveRequest, request: Request):
        if not live_lock.acquire(blocking=False):
            raise HTTPException(409, "A live batch is already running")
        try:
            client = (live_client_factory or OllamaClient)()
            cases, records, traces, report, manifest = execute_live(
                client, payload.model, payload.seed, payload.repeats, payload.mode, payload.num_predict, payload.parsing
            )
            return store(request).save("live", cases, records, traces, report, manifest)
        except ProviderError as exc:
            raise HTTPException(503, str(exc)) from exc
        finally:
            live_lock.release()

    @app.post("/v1/evaluations", status_code=201)
    def evaluate(payload: EvaluationRequest, request: Request):
        try:
            report = evaluate_batch(parse_cases(payload.cases), parse_runs(payload.runs), payload.traces)
            if payload.traces and {t["run_id"] for t in payload.traces} != {r["run_id"] for r in payload.runs}:
                raise ContractError("imported traces must cover the whole batch")
        except (ContractError, RecursionError) as exc:
            raise HTTPException(422, "Invalid evaluation contract") from exc
        return store(request).save("imported", payload.cases, payload.runs, payload.traces or [], report)

    @app.get("/v1/live-comparisons")
    def live_comparisons(request: Request, limit: Limit = 25):
        return {"items": store(request).list_live_comparisons(limit)}

    @app.get("/v1/batches")
    def list_batches(request: Request, limit: Limit = 25, offset: Offset = 0):
        return {"items": store(request).list_batches(limit, offset), "limit": limit, "offset": offset}

    @app.get("/v1/batches/{batch_id}")
    def batch(batch_id: UUID, request: Request):
        return require_batch(request, batch_id)

    @app.get("/v1/batches/{batch_id}/runs")
    def list_runs(batch_id: UUID, request: Request, limit: Limit = 50, offset: Offset = 0,
                  status: Literal["pass", "fail", "error"] | None = None):
        require_batch(request, batch_id)
        return {"items": store(request).list_runs(str(batch_id), limit, offset, status),
                "limit": limit, "offset": offset}

    @app.get("/v1/batches/{batch_id}/runs/{run_id:path}")
    def run(batch_id: UUID, run_id: str, request: Request):
        row = store(request).get_run(str(batch_id), run_id)
        if row is None:
            raise HTTPException(404, "Run not found")
        return row

    return app


app = create_app()
