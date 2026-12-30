# Dashboard

The local dashboard is a same-origin HTML, CSS and JavaScript client served from the existing FastAPI process. All displayed batch records and run details come from the API. It loads recent batch pages and fetches the selected batch's run summaries in pages of up to 200. Filtering and UI pagination operate on the loaded batch. The inspector fetches a full run on demand, including its detailed trace and evaluation checks. Browser text rendering uses textContent for data received from the API.

A chart segment selects both a scenario and its classification. A positive label is a detected violation. A correct acceptance means a valid run passed. A missed violation means a run with a ground-truth rejection label was accepted. These classifications are available only for controlled experiments.

The manifest download contains experiment metadata and trial labels, not full trace exports. The CLI can still write the original JSON batch artifacts. New synthetic batches display argument-aware and legacy detection rates; existing batches without a profile are labeled legacy. The UI is for synthetic local experiments. The API has no authentication and is not suitable for public exposure. The Live agent form uses a locally installed Ollama model, with model telemetry displayed in its run inspector.

## Browser smoke check

Start the server with an empty disposable SQLite database. Install Playwright separately if desired. The browser smoke script requires Chromium (either installed via `python -m playwright install chromium` or via its command-line path option). Run it with the local server URL. It creates a seeded experiment and demo, verifies filters and pagination, opens a detected wrong-argument trace, tests manifest download and restores saved history on reload. It also checks a 390px viewport. The script writes test records to the configured database, so use a disposable database.

The v0.8 live form selects per-turn token budgets and strict or explicit think-suffix parsing. The diagnostics panel displays terminal categories and normalization counts. The comparable batches panel shows recent matched batches and labels their settings; it does not infer missing historical timing.
