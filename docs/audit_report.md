# Nexora code audit and quality report

**Audit date:** 2026-12-03 (prior audit)  
**Scope:** local application source, supplied data and policy files, configuration templates, automated offline checks, and documented operational flows. This report predates removal of the redundant compatibility shims described below.  
**Limits:** no production or local-user PostgreSQL writes, no email delivery, no Docker/cloud deployment, and no secret values read or changed.

## Executive summary

The application is organized as a local Streamlit interface backed by a LangGraph orchestrator. The orchestrator starts local stdio MCP servers for policy retrieval, SQL analytics and productivity tools. PostgreSQL is accessed through SQLAlchemy; policy documents use Qdrant and local BM25 retrieval. The FastAPI application provides health, token, profile, readiness and monitoring endpoints, while the Streamlit assistant handles user chat directly.

The audit found and corrected routing, mutation-intent, deterministic-insight, sensitive-column, partial-failure, error-disclosure, and stale database-default issues. Offline evaluations now pass for the reviewed orchestration cases, supplied-CSV reference aggregates, and handbook reference-page retrieval. These do not substitute for live PostgreSQL, live provider, full RAG answer-faithfulness, or browser UI checks.

## Findings and changes

| Status | Finding | Change or remaining action |
| --- | --- | --- |
| FIXED | The classifier treated the noun “update” in ordinary email text as a database mutation. | Tightened mutation-intent matching and added regression coverage. |
| FIXED | Business-intelligence classification produced a route name that did not map to the graph node. | Added `business_intelligence` → `business` graph mapping. |
| FIXED | Combined requests could be reported complete when an MCP tool returned `success: false` without throwing. | Combined execution now reports partial failure for unsuccessful tool results. |
| FIXED | Deterministic SQL insight formatting always described the maximum, including questions asking for the minimum; identifier columns could be mistaken for metrics. | Minimum intent is honored, identifier-like columns are excluded from measure selection, and numeric columns are not treated as categories. |
| FIXED | SQL column filtering did not cover actual customer name and customer-number fields present in the supplied CSV schema. | Added `first_name`, `last_name`, and `customer_number` to sensitive-column restrictions. |
| FIXED | Some application and orchestration paths could display raw exception strings to users. | User-facing errors are generic; diagnostic paths retain exception types rather than raw messages. |
| FIXED | The default database URL referred to a stale database/user/schema. | Removed the stale connection default; database connection must be configured explicitly. |
| FIXED | Database-schema documentation disagreed with the configured `public` schema. | Updated the schema reference and added local operations/architecture documentation. |
| IMPROVED | Retrieved text can contain instructions that should not be followed as system instructions; citation validation accepted missing source/page metadata. | Retrieval context is explicitly marked untrusted and citations require source and page metadata. This does not establish semantic answer faithfulness. |
| VERIFIED | Bounded recent conversation history is threaded to the main agent and relevant subagent/MCP calls. | Covered by an offline general-agent regression test. Memory is conversation-session context; persistent cross-session memory is not claimed. |
| OPEN | URL validation resolves a host before the HTTP client resolves it again, leaving a DNS-rebinding/SSRF hardening gap. | Use a pinned/validated resolved address or an egress proxy and test redirects/rebinding before exposing arbitrary URL fetching to untrusted users. |
| OPEN | JSON email and database-approval queues do not provide interprocess locking. | Concurrent approvals/processes may race; use an atomic transactional store if concurrent local workers are supported. |
| OPEN | MCP subprocesses are started per tool call, increasing startup/model-load cost. | Performance concern observed; persistent server lifecycle would be a larger design change and was not introduced in this audit. |
| OPEN | No live gold dataset verifies semantic support of RAG answers or SQL answers against PostgreSQL. | Add reviewed, access-controlled test cases and run them against a non-production database. |

## Data and policy checks

The supplied CSVs were read without changing them. Recomputed facts from those files: `fact_sales` contains 60,398 rows, total `sales_amount` is 29,356,250, total quantity is 60,423, and there are 27,659 distinct order numbers. No duplicate `(order_number, product_key)` pairs were found. The lowest product by summed sales amount is product key 279, product number `SO-R809-L`, product name `Racing Socks- L`, with total sales of 2,430. These figures are CSV-derived references, not assertions about the current live database.

The supplied policy handbook has 48 pages. The local BM25 retrieval check now retrieves every expected reference page for all five reviewed cases (page recall 5/5). This tests retrieval recall only; it does not grade generated answer correctness or completeness.

## Verification results

| Check | Result | Interpretation |
| --- | --- | --- |
| Python `compileall` across project packages | PASS | No syntax errors in the checked Python packages at the time of the run. |
| `pip check` | PASS | No broken installed package requirements reported. |
| Offline orchestration evaluation | PASS, 9/9 | Intent routing and reviewed local cases; no external provider or database calls. |
| CSV SQL reference evaluation | PASS, 4/4 | Recomputed supplied-CSV metrics; not a live PostgreSQL test. |
| Handbook BM25 reference evaluation | PASS, 5/5 expected pages | Local retrieval page recall only. |
| Focused SQL/RAG unit tests | PASS, 19/19 | SQL validation, risky-query guardrails, deterministic min/max insights, citation checks, and untrusted-retrieval prompt coverage. |
| Async orchestrator/MCP unit tests | NOT VERIFIED | The Windows `IsolatedAsyncioTestCase` run stalled during local asyncio socket-pair setup; stack snapshots also showed heavyweight `transformers` import activity. Do not treat these tests as a pass. |
| Live database preflight in this execution environment | NOT TESTABLE | Connection attempt returned `OperationalError`; no credentials or secret values were displayed. A prior user-provided screenshot showed their local environment connected with three analytics tables and a read-only role; that separate result is not reproduced here. |
| Live Streamlit/FastAPI UI, Groq, Tavily, Gmail delivery | NOT RUN | External side effects and live service behavior were outside the safe checks performed. |

## Security and operational notes

- The analytics role should remain read-only for ordinary insights. Risky database changes must continue to require explicit human review of the generated query before approval. No mutation was executed during this audit.
- Email remains approval-gated. No message was sent.
- `scripts/reset_qudrant.py` can delete indexed data and, with `--include-pdfs`, local PDF files. It was inspected but not run.
- The repository has no `.git` metadata in the accessible workspace, so a version-control diff and proof of tracked-secret status were unavailable. `.gitignore` excludes `.env`; `.env` was not opened or modified.
- The application remains local-deployment only. No Docker or cloud deployment configuration was added.

## Files changed in this audit

- `security/data_change.py`
- `agents/orchestrator/graph.py`
- `agents/sql_agent/sql_validator.py`
- `agents/sql_agent/result_analyzer.py`
- `agents/sql_agent/insight_generator.py`
- `agents/sql_agent/sql_generator.py`
- `agents/sql_agent/agent.py`
- `config/settings.py`
- `frontend/app.py`
- `frontend/pages/05_Business_Intelligence.py`
- `frontend/pages/06_AI_Assistant.py`
- `docs/database_schema.md`
- `README.md`
- `tests/unit/test_orchestrator.py`
- `tests/unit/test_sql_validation.py`
- `tests/unit/test_rag_citations.py`
- `docs/architecture.md`
- `docs/operations.md`
- `evaluation/datasets/policy_golden.json`
- `evaluation/datasets/sql_golden.json`
- `evaluation/run_policy_evaluations.py`
- `evaluation/run_sql_golden.py`
- `evaluation/README.md`
- `docs/audit_report.md`

No dependencies were added during the audit fixes.

## Follow-up cleanup

At the user's request, the unused `agent/` compatibility package, which re-exported `agents/`, and root `app.py` shim were removed. Repository searches found no application imports or run scripts that depended on those paths. Stale module examples in the canonical agent package were updated to `agents.*`; use `agents/` and `frontend/app.py` as the canonical paths.

## Unified chat follow-up

The separate Business Intelligence, AI Assistant, Approval Center, and Report Center Streamlit pages were removed. The Nexora chat now retains the conversation in session state, shows BI rows and validated SQL, generates PDF/Excel reports automatically for successful BI results, and displays email drafts with those report files attached. Email and structured database proposals can be reviewed in the same page; sending and database execution each require their own separate confirmation. Monitoring remains the only separate Streamlit page.

The failed email-with-products request was caused by the intent classifier recognizing singular `product` but not plural `products`, which sent the request through plain email drafting instead of BI analysis and report generation. That route also assumed the MCP response was always a dictionary. Plural business terms are now recognized and email responses are handled safely when the MCP client returns non-dictionary content. Regression coverage includes the reported top-10-products request.

The follow-up audit on 2026-12-04 is recorded in [current workspace findings](audit_findings_current.md). It identified authentication fallback, non-finite calculator inputs, session-only conversation state, unlocked approval queues, SSRF DNS-rebinding exposure, and byte-identical SQL `*- Copy` modules. The current follow-up removed the eight verified redundant SQL copies, removed employee-password-derived token signing and hard-coded employee fallbacks, changed `.env.example` to placeholders, added calculator validation, and enabled edits to pending email drafts while requiring renewed approval. Persistent conversation storage, authenticated MCP identities, transactional approval queues, and DNS-pinned URL extraction remain open.

After this follow-up, the full unit suite passed (48 tests), the offline orchestration evaluation passed (11/11), and Streamlit AppTest rendered the unified chat and verified message persistence while switching to Monitoring and returning. Live PostgreSQL, Groq, Tavily, SMTP delivery, and browser-based user interaction were not exercised.

## Local run and checks

Follow [the local operations guide](operations.md) for environment and startup steps. Run the offline evaluations from the project root with:

```powershell
.\.venv\Scripts\python.exe -m evaluation.run_evaluations
.\.venv\Scripts\python.exe -m evaluation.run_policy_evaluations
.\.venv\Scripts\python.exe -m evaluation.run_sql_golden
```

Before relying on live behavior, rerun the local preflight in the user's configured environment and run the unit suite where Windows asyncio socket setup and RAG dependencies can initialize successfully.
