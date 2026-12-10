# Local operations guide

## Requirements and setup

Use Windows PowerShell from the project root. Install Python 3.11 or newer and run:

```powershell
.\scripts\setup_local.ps1
```

The setup script creates `.venv`, copies `.env.example` only if `.env` is absent, and installs `requirements.txt`. It keeps an existing `.env` unchanged. Configure `DEMO_USERNAME`, employee profile fields, `DEMO_PASSWORD_HASH`, a random `API_SIGNING_KEY` (at least 32 characters), `DATABASE_URL`, `GROQ_API_KEY`, `QDRANT_URL` and `QDRANT_API_KEY`. Tavily and Gmail settings are needed only for those optional tools. Generate an Argon2id password hash with `python -m scripts.hash_demo_password`; token signing has no password-based fallback. For a fresh setup, create fresh local credentials and do not reuse credentials that may have been exposed previously.

Activate the environment and install dependencies manually when not using the setup script:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Generate a signing key on the local machine, then put the result in `.env` yourself:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

If PowerShell blocks the script, use a process-only bypass, for example:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_local.ps1
```

This does not change the machine execution policy. Keep `.env` private. `EMAIL_DRY_RUN=1` is the safe configuration for email testing.

## Database

The application expects the PostgreSQL database, schema and allowlisted analytics tables configured by `DATABASE_URL`, `DB_SCHEMA` and `SQL_ALLOWED_TABLES` (the supplied data uses `public`, `dim_customers`, `dim_products`, and `fact_sales`). Use a read-only `DATABASE_URL` for insights. The CSV loader refuses existing tables and requires a separate writer connection to create a fresh schema; it can add key constraints when it creates those tables. Do not rerun ingestion against the existing database as a repair step. The SQL change proposal tool is separate and requires a human-approved proposal plus `DATABASE_WRITE_URL` for execution.

For a new local PostgreSQL setup, create separate writer and read-only roles from `psql` (replace each placeholder locally):

```sql
CREATE ROLE nexora_writer LOGIN PASSWORD 'REPLACE_WITH_FRESH_WRITER_PASSWORD';
CREATE ROLE nexora_ro LOGIN PASSWORD 'REPLACE_WITH_FRESH_READONLY_PASSWORD';
CREATE DATABASE nexora_db OWNER nexora_writer;
```

Load supplied CSVs only into an empty database, using the writer URL temporarily as `DATABASE_URL`:

```powershell
python -m scripts.ingest_csvs data/raw --schema public
```

Then grant read access and set the read-only URL as `DATABASE_URL`:

```sql
GRANT CONNECT ON DATABASE nexora_db TO nexora_ro;
\c nexora_db
GRANT USAGE ON SCHEMA public TO nexora_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO nexora_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE nexora_writer IN SCHEMA public GRANT SELECT ON TABLES TO nexora_ro;
```

The loader uses one transaction for schema creation, all CSV tables, and constraints. It refuses existing tables, and filename collisions after PostgreSQL identifier normalization fail before a connection is opened.

Check the live database without modifying rows:

```powershell
.\.venv\Scripts\python.exe -m scripts.local_preflight
```

The preflight checks table existence and INSERT/UPDATE/DELETE privileges. It does not report table row contents.

## Start and stop

```powershell
.\scripts\run_local.ps1
```

Open `http://127.0.0.1:8501`. The launcher starts FastAPI at `http://127.0.0.1:8000` and Streamlit on loopback, then checks their health. The Nexora page is the single conversational interface for company policies, BI, downloadable reports, and in-chat email approval. Monitoring remains a separate operational page. Chat state persists across page switches in the same browser session. The launcher uses local logs and a PID manifest under ignored `outputs/`.

```powershell
.\scripts\stop_local.ps1
```

Deployment is local only. No Docker or cloud configuration is included. PostgreSQL is a separately installed service; Groq, Qdrant, Tavily, and Gmail SMTP remain external integrations.

## API routes

| Route | Access | Purpose |
| --- | --- | --- |
| `GET /health` | Public | FastAPI liveness check |
| `POST /auth/token` | Public; credential checked and rate limited | Issue a signed bearer token |
| `GET /api/profile` | Bearer token | Return the configured demo profile |
| `GET /api/ready` | Bearer token | Check the analytics DB and allowlisted tables |
| `GET /api/monitoring/summary` | Bearer token | Return local aggregate telemetry |

The Streamlit UI does not currently use these endpoints for chat or page data; its login gate is implemented separately in `security.streamlit_auth`.

## Checks and limitations

Run local automated checks:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests\unit -v
.\.venv\Scripts\python.exe -m evaluation.run_evaluations
```

The orchestration dataset is synthetic and checks intent classification, not real answer quality or live tool execution. Unit MCP tests use local in-process servers. No automated browser end-to-end suite or reviewed golden set for the supplied handbook and live database is currently provided. Live Groq, Tavily, Gmail, Qdrant, PDF/OCR, and PostgreSQL integration results must be reported separately from mocked/offline checks.
