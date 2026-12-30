"""Transactional storage for evaluation batches, using PostgreSQL or SQLite."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON, Column, ForeignKey, Integer, MetaData, String, Table,
    UniqueConstraint, create_engine, event, insert, select, text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()
document = JSON().with_variant(JSONB(), "postgresql")
batches = Table(
    "batches", metadata,
    Column("batch_id", String(36), primary_key=True),
    Column("created_at", String(40), nullable=False, index=True),
    Column("kind", String(32), nullable=False),
    Column("schema_version", String(16), nullable=False),
    Column("cases", document, nullable=False),
    Column("summary", document, nullable=False),
    Column("experiment", document),
)
runs = Table(
    "runs", metadata,
    Column("batch_id", String(36), ForeignKey("batches.batch_id"), primary_key=True),
    Column("run_id", String, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("case_id", String, nullable=False),
    Column("status", String(16), nullable=False),
    Column("record", document, nullable=False),
    Column("trace", document),
    Column("verdict", document, nullable=False),
    UniqueConstraint("batch_id", "position"),
)


class Store:
    def __init__(self, url: str):
        # Require a driver explicit in the URL, so PostgreSQL uses psycopg 3.
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        self.engine = create_engine(url, pool_pre_ping=True)
        if self.engine.dialect.name not in ("sqlite", "postgresql"):
            self.engine.dispose()
            raise ValueError("only SQLite and PostgreSQL are supported")
        if self.engine.dialect.name == "sqlite":
            @event.listens_for(self.engine, "connect")
            def enable_foreign_keys(connection, _):
                connection.execute("PRAGMA foreign_keys=ON")

    def initialize(self):
        metadata.create_all(self.engine)

    def close(self):
        self.engine.dispose()

    def health(self):
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))

    def save(self, kind, cases, records, traces, report, experiment=None):
        batch_id = str(uuid4())
        timestamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        verdicts = {r["run_id"]: r for r in report["runs"]}
        events = {t["run_id"]: t for t in traces}
        expected = {r["run_id"] for r in records}
        if len(expected) != len(records) or verdicts.keys() != expected or (
            traces and (events.keys() != expected or len(traces) != len(expected))
        ):
            raise ValueError("inconsistent batch records")
        with self.engine.begin() as conn:
            conn.execute(insert(batches), dict(
                batch_id=batch_id, created_at=timestamp, kind=kind,
                schema_version=report["schema_version"], cases=cases,
                summary=report["summary"], experiment=experiment,
            ))
            conn.execute(insert(runs), [
                dict(batch_id=batch_id, run_id=r["run_id"], position=i,
                     case_id=r["case_id"], status=verdicts[r["run_id"]]["status"],
                     record=r, trace=events.get(r["run_id"]), verdict=verdicts[r["run_id"]])
                for i, r in enumerate(records)
            ])
        return self.get_batch(batch_id)

    def get_batch(self, batch_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(batches).where(batches.c.batch_id == batch_id)).mappings().one_or_none()
            return dict(row) if row is not None else None

    def list_batches(self, limit, offset):
        query = select(batches.c.batch_id, batches.c.created_at, batches.c.kind, batches.c.summary)
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(
                query.order_by(batches.c.created_at.desc(), batches.c.batch_id.desc()).limit(limit).offset(offset)
            ).mappings()]

    def list_live_comparisons(self, limit):
        query = select(batches.c.batch_id, batches.c.created_at, batches.c.summary,
                       batches.c.experiment).where(batches.c.kind == "live")
        with self.engine.connect() as conn:
            rows = conn.execute(query.order_by(batches.c.created_at.desc(),
                                               batches.c.batch_id.desc()).limit(limit)).mappings()
            return [dict(row) for row in rows]

    def list_runs(self, batch_id, limit, offset, status=None):
        query = select(runs.c.run_id, runs.c.case_id, runs.c.status, runs.c.position).where(runs.c.batch_id == batch_id)
        if status is not None:
            query = query.where(runs.c.status == status)
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(query.order_by(runs.c.position).limit(limit).offset(offset)).mappings()]

    def get_run(self, batch_id, run_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(runs).where(
                runs.c.batch_id == batch_id, runs.c.run_id == run_id
            )).mappings().one_or_none()
            return dict(row) if row is not None else None
