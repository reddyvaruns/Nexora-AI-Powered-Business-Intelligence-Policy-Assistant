# Nexora

Nexora is an enterprise business intelligence and company policy assistant. Development is local and Docker-free.

## Phase 1: local foundation

### Prerequisites

- Python 3.11 or newer
- PostgreSQL 15 or newer, installed and running locally
- The supplied CSV files in `data/raw/` (`dim_customers.csv`, `dim_products.csv`, `fact_sales.csv`)

Configure a local PostgreSQL database and a dedicated read-only analytics role in `.env`. Keep `.env` local. `.env.example` contains placeholders only and shows the Psycopg 3 connection URL shape. It also documents the Tavily, Gmail SMTP, Groq, and Qdrant integrations without storing endpoint credentials. Gmail uses `smtp.gmail.com` with an app password. Email delivery remains approval-gated in the productivity phase.

The screenshots show the three data tables already in PostgreSQL's `public` schema and `nexora_ro` has read-only access. Keep that role read-only for BI queries; do not give it table creation rights. If you need to load fresh CSVs, run the ingestion script with a separate database writer role. The loader refuses to replace existing tables.

### Install and run

Use the Windows local setup and launch steps in [docs/operations.md](docs/operations.md). To load fresh CSVs, see the safeguards in `python -m scripts.ingest_csvs --help`; use a separate writer role.

### Phase 1 data strategy

The supplied data contains 18,484 customers, 295 products, and 60,398 sales lines. The loader preserves source columns, converts date columns, reports inferred types and null counts, and verifies the observed dimension and sales keys before loading. `customer_key` and `product_key` are unique dimension keys; the sales data has no orphan customer/product keys and `order_number + product_key` is unique. The loader installs those primary and foreign key constraints when it creates tables. There are 19 missing sales order dates, 337 missing customer countries, and 7 missing product category/subcategory/maintenance values; these remain null. PostgreSQL is a native local dependency; no Docker files or Docker setup are used. See [docs/database_schema.md](docs/database_schema.md) for the supplied data profile and [docs/architecture.md](docs/architecture.md) for the execution map.

## Phase 2: policy RAG

Policy ingestion extracts PDF text and tables, chunks them with page metadata, embeds them, and indexes them in Qdrant. Retrieval combines BM25 and semantic search, fuses results, and reranks the candidates. Answers fail closed when citations are missing or refer to chunks outside the retrieved set. The company handbook is in `data/raw/`.

For scanned PDFs, the Python package `pytesseract` is included in requirements; install the Tesseract OCR application separately and ensure it is available on `PATH`. Run unit checks with `python -m pytest tests/unit` after installing the requirements.

## Phase 3: business intelligence

The Nexora chat uses schema retrieval, the central metric glossary, Groq SQL generation, SQLGlot table/column validation, and PostgreSQL read-only transactions with row and time limits. `SQL_ALLOWED_TABLES` limits access to the three supplied business tables. Revenue, units sold, order count, and average order value are defined in `agents/sql_agent/metrics.json`. Schema and metric indexing is non-destructive and can be refreshed with `python -m agents.sql_agent.agent --index`.

Database changes use structured INSERT/UPDATE/DELETE proposals. UPDATE and DELETE require every logical key, proposals capture the before-state, and execution is a separate approval-gated call. The current `nexora_ro` role cannot execute changes. Configure a separate `DATABASE_WRITE_URL` only when a write workflow is explicitly being used.

## Phase 4: three local MCP servers

The project exposes exactly three MCP servers over local stdio: `rag_server` for policy search, citations and PDF ingestion; `sql_server` for read-only insights and separate risky change proposals; and `productivity_server` for Tavily research, deterministic calculators, and Gmail tools. No Docker files or Docker deployment are used.

Run each server from the project root in its own terminal or configure it as a local MCP subprocess:

```powershell
python -m mcp_servers.rag_server.server
python -m mcp_servers.sql_server.server
python -m mcp_servers.productivity_server.server
```

The SQL server's `propose_risky_query` returns the exact generated SQL and before-state preview without executing it. Review and approve it in the Nexora chat; only then can `execute_approved_query` run it, after a separate execution confirmation. That tool also requires `DATABASE_WRITE_URL`, which remains unset for the read-only PostgreSQL role. Email drafts are reviewed and approved in the same chat. Pending drafts can be edited; each saved edit remains pending and must be reviewed and approved before sending. `send_email` rejects drafts until the exact draft is approved and separately confirmed for sending. `EMAIL_DRY_RUN=1` keeps sends in dry-run mode; set it to `0` in `.env` to send through Gmail SMTP after approval.

## Phase 5: LangGraph orchestration

The single Nexora chat uses a bounded LangGraph workflow to validate the question, classify intent, route it, invoke the relevant local MCP server through a stdio MCP client, and return tool results, execution status, SQL details, and policy citations. Policy and BI questions can run together. Successful BI results automatically create downloadable PDF and Excel reports in the same chat. Requests for an email with business findings create a pending draft with both report files attached. Review and approve the exact draft in the chat; sending requires a separate confirmation. Risky database changes continue to require a human-reviewed proposal.

Open the Streamlit app at `http://127.0.0.1:8501` and use the **Nexora** page. MCP calls are bounded by `ORCHESTRATOR_TOOL_TIMEOUT_SECONDS` (120 seconds by default). The classifier handles common policy, BI, web, calculator, and email requests with deterministic routing; general chat uses the configured Groq model. Chat history stays in the Streamlit session when switching to Monitoring and back.

## Phase 6: verified report generation

Successful business-insight requests automatically create a downloadable PDF and Excel report beside the response in the Nexora chat. Reports include the business question, source outputs, methodology, assumptions, validated policy citations, findings, and a conservative recommendation grounded in the returned ranking when available. Recommendations do not infer causes. Excel includes the SQL evidence and returned rows, plus a chart when numeric data is available. The PDF includes up to 25 returned rows for readable printing; Excel carries the full row set included by the SQL tool. Recent reports remain available in the chat sidebar.

Report creation is blocked for failed and partial results. A business-email request may create a report when its SQL analysis succeeded even though the email itself is awaiting approval. Policy citation numbers must resolve to retrieved source and page metadata. Numeric literals in BI findings are checked against source SQL rows and result statistics; unsupported finding lines are excluded and noted in the preview. Reports and history are stored locally under `data/generated_reports/` and `outputs/report_history.jsonl`. Install the PDF and workbook libraries with `python -m pip install -r requirements.txt`.

## Phase 7: security, audit and evaluation

All Streamlit pages require the configured employee login. Credentials are verified with Argon2id; set `DEMO_PASSWORD_HASH` to a hash generated by `python -m scripts.hash_demo_password` instead of storing `DEMO_PASSWORD` in `.env`. Set a separate random `API_SIGNING_KEY` of at least 32 characters; token signing never falls back to employee credentials. Sessions expire after `SESSION_IDLE_SECONDS`. FastAPI keeps `/health` public and protects other routes with short-lived signed bearer tokens. API login attempts are rate-limited and request bodies are capped at 1 MB. PDF uploads are limited to 25 MB and checked for a PDF signature.

Input checks block suspicious prompt overrides and secret disclosure requests. SQL business queries reject wildcard column access, writes, and sensitive columns such as email, phone, birth date, and gender. Secret-like values are redacted from assistant traces. The RAG and web summarization prompts treat retrieved text as untrusted evidence. Email and database approvals remain explicit. Audit and telemetry events are written locally to `outputs/nexora_events.jsonl`; prompts, SQL text, email addresses, and message bodies are not logged. SQL-change and email workflows also keep their action-specific audit logs. Model tokens, call durations, retrieval/citation counts, query outcomes, report status, and failure types are recorded. Cost estimates appear only when `GROQ_INPUT_COST_PER_MILLION` and `GROQ_OUTPUT_COST_PER_MILLION` are configured.

Run the deterministic routing and input-guardrail smoke evaluation with `python -m evaluation.run_evaluations`. Generic evaluation metrics for RAG retrieval/citations/faithfulness, SQL success/result/metric consistency, orchestration routing, and report completeness are in `evaluation/metrics.py`; regression cases are in `tests/unit/`. Live RAG and SQL quality scores require labeled source documents and expected query results, so the offline smoke run does not claim those scores.

## Phase 8: local deployment

Deployment is local only. FastAPI, Streamlit, and all three MCP servers run on the local machine; the PowerShell launcher binds the web apps to `127.0.0.1`. PostgreSQL remains a separately installed local service. Tavily, Groq, Gmail SMTP, and the configured Qdrant endpoint remain external integrations and need their own credentials/network access. There is no Docker or cloud deployment setup in this project.

### One-time setup on Windows

From the project root in PowerShell:

```powershell
.\scripts\setup_local.ps1
```

If this Windows account blocks local scripts, run them with a one-time process-level policy override, for example `powershell -ExecutionPolicy Bypass -File .\scripts\setup_local.ps1`. This does not change the system execution policy.

The script creates `.venv` if needed, installs `requirements.txt`, and copies `.env.example` to `.env` only if `.env` does not already exist. Fill in the existing local database URL, Groq and Qdrant credentials, and employee password configuration. Optional Tavily and Gmail values enable web search and mail. Keep `.env` private. To use a stored Argon2id hash, run `python -m scripts.hash_demo_password` and set `DEMO_PASSWORD_HASH` in `.env`.

### Validate and start

Run the configuration and read-only PostgreSQL preflight:

```powershell
.\.venv\Scripts\python.exe -m scripts.local_preflight
```

To check local configuration without connecting to PostgreSQL, append `--skip-database`. Then launch both local processes:

```powershell
.\scripts\run_local.ps1
```

The launcher checks the preflight and ports, starts FastAPI and Streamlit as hidden local processes, and checks the API health endpoint. Open `http://127.0.0.1:8501` for the single interface combining policy, BI, report downloads, and in-chat email approvals. Monitoring remains a separate operational page. Chat state persists across page switches in the same browser session. The API liveness endpoint is `http://127.0.0.1:8000/health`; authenticated database readiness is available at `/api/ready`. Logs and process IDs are kept under the ignored `outputs/` directory. Stop the processes with:

```powershell
.\scripts\stop_local.ps1
```

For visible terminals instead, run `.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000` in one terminal and `.\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501` in another. Start MCP servers manually only when inspecting one directly; the orchestrator launches each server as a local stdio subprocess when it needs a tool.

CSV ingestion, when needed with a separate writer account, is `python -m scripts.ingest_csvs data/raw --schema public`. The configured BI connection remains read-only. Run all local checks with `python -m unittest discover -s tests/unit`; run the offline routing evaluation with `python -m evaluation.run_evaluations`.

## Architecture, operations, and audit

- [Architecture and request flow](docs/architecture.md)
- [Local installation, configuration, API, and testing](docs/operations.md)
- [Current audit findings and verification limits](docs/audit_report.md)
