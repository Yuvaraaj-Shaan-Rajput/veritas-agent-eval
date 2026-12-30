# v0.4 API and storage

The API wraps the existing deterministic engine. Evaluation code does not depend on SQLAlchemy or FastAPI. Each POST executes synchronously and stores its results in a single database transaction. A generated UUID identifies the batch and a composite key (batch_id, run_id) identifies a run. Positions maintain replay order.

```mermaid
erDiagram
    BATCHES ||--o{ RUNS : contains
    BATCHES {
        string batch_id PK
        string created_at
        string kind
        json cases
        json summary
        json experiment
    }
    RUNS {
        string batch_id PK, FK
        string run_id PK
        int position
        string case_id
        string status
        json record
        json trace
        json verdict
    }
```

PostgreSQL uses JSONB for nested records. SQLite uses the SQLAlchemy JSON type. PostgreSQL deployments use psycopg 3 and the configured database URL. The SQLite backend is convenient for local demos. Schema initialization is idempotent for the current schema only; there is no automatic schema migration.

The three creation endpoints have distinct provenance:
- demo: six local scripts executed by the collector.
- experiment: seeded local fault scenarios and independent expected labels.
- imported: a caller supplies cases and observed runs. A trace is unavailable, and a supplied successful call claim is not authenticated.

The store retains compact input, detailed trace when available, and the verdict. A batch is immutable through the API. Duplicate run IDs are forbidden within a batch but allowed across batches. A failed database write rolls back the batch and every inserted run. The batch creation response is 201 even if a run fails evaluation. Invalid Pydantic inputs and contract violations return 422. Unknown batches and runs return 404. Database operation failures during a request return 503 without exposing connection credentials. A database startup failure prevents the API from starting. The experiments endpoint limits repetitions to 1–100 per request (up to 1,600 scripted runs), and listing endpoints cap each page at 200 records.

The current schema is intentionally a development prototype. There is no authentication, transport security, multi-tenant boundary, migration framework, background worker, or general HTTP request-size limit. Only run it against local synthetic data. All payloads may be stored in plaintext. The current trace records arguments but the evaluation contract does not yet score them.
