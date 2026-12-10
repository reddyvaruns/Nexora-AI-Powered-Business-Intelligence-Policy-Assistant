# Current workspace audit

**Date:** 2026-12-04  
**Scope:** project-owned source, configuration templates, documentation, and tests. `.env`, generated outputs, supplied data, and the local virtual environment were excluded from content inspection. No local user data was changed.

## Audit findings recorded before cleanup

| Area | Current finding | Initial status |
| --- | --- | --- |
| Orchestration | The main chat routes through LangGraph to three local stdio MCP servers. It starts a new subprocess per tool call. | Present; performance concern |
| Conversation memory | `security/conversation.py` bounds and sanitizes history, but the Streamlit chat stores it in session state only. No durable conversation store or employee-scoped conversation API exists. | Open |
| Authentication | Login and token code has fallback usernames; employee profile values have hard-coded defaults; signing can be derived from the employee password/hash when the dedicated key is absent. | Security gap |
| Approval workflows | Email and data-change approvals are JSON files. State transitions are read-modify-write without cross-process locking. | Reliability gap; edits now stay pending and require fresh approval |
| Calculator | AST restrictions are in place, but non-finite values and math-domain errors are not consistently rejected. Financial and percentage tools also accept NaN/infinity. | Correctness gap |
| Web extraction | Redirects are checked and response size is bounded, but DNS is resolved during validation and then resolved again by Requests, so rebinding remains possible. | Security gap |
| SQL | SQLGlot parsing, table allowlisting, column checks, and row limiting are present. Alias/CTE column validation needs additional adversarial coverage. | Partially covered |
| Productivity imports | Orchestrator, context, email, and web modules referenced a nonexistent `email.llm` module; the shared LLM is `agents.productivity_agent.llm`. | Fixed; import regression test added |
| Tool result status | Some email, policy, web and calculation routes could accept malformed or unsuccessful MCP results as completed. | Added result checks for policy/email/web and dry-run email outcomes |
| CSV setup | Normalized filenames could collide, and each CSV table committed separately so a later failure could leave partial ingestion. | Reject collisions and load schema, tables, and constraints in one transaction |
| Frontend paths | Report downloads did not constrain paths to the report output folder; the UI could show success without verifying database-change status. | Added report-root checks and require `status == executed` |
| Duplicate modules | Eight `*- Copy` SQL modules were byte-identical to canonical files. Project search found no imports of the copy filenames; runtime imports point to canonical modules. | Removed after audit record |
| Environment template | `.env.example` had example identity values, a fixed Qdrant endpoint, and a database URL with placeholder credentials. | Replaced with blanks and generic placeholders |
| Repository metadata | The accessible workspace has no `.git` directory, so tracked-file status and a source-control diff are unavailable. | Limitation |

## Scope and verification limits

This is a current-state audit snapshot, not a claim that every requirement in the supplied master prompt is implemented. Live PostgreSQL, Groq, Qdrant, Tavily, Gmail SMTP, and browser workflows require the user's local service credentials and were not exercised as part of this audit. No destructive index reset, email send, database mutation, or user-data deletion was performed.

## Changes completed after the initial audit

- Removed fallback usernames and employee IDs from the authentication, token, approval and profile paths. Missing employee identity now fails closed for approvals and login.
- Removed token-signing derivation from employee passwords and password hashes. `API_SIGNING_KEY` is now mandatory for token issuance.
- Changed `.env.example` to contain blank identity/provider values and a generic database URL placeholder; documented fresh credential setup.
- Added calculator validation for non-finite results, math-domain errors, finance inputs, SIP rate boundaries and invalid percentage ranges.
- Deleted eight byte-identical, unreferenced SQL `*- Copy` files. Retained canonical modules and the two empty package `__init__.py` files required by Python package discovery.
- Fixed shared LLM import paths; added a regression import test.
- Added tool-result status checks to prevent false completion for malformed policy/email/web responses and dry-run email sends.
- Changed CSV ingestion to reject normalized table-name collisions and use one PostgreSQL transaction for schema creation, all tables, and constraints; added rollback tests.
- Constrained report downloads to the generated-report directory and made the UI verify a database-change execution status before showing success.
- Added a pending-only email draft editor. Edited content remains pending and the review checkbox is cleared, requiring a separate approval of the updated draft.
- Added calculator, signing, email editing, CSV and import regression tests. Focused offline suite: 40 tests passed and one FastAPI `TestClient` test deselected; four new CSV/import/email-edit tests passed. Offline orchestration evaluation: 11/11; handbook page-recall evaluation: 5/5; CSV SQL reference evaluation: 4/4. `compileall` and `pip check` passed.
- Async MCP/orchestrator tests and the FastAPI `TestClient` test stalled on Windows and were interrupted; they are not reported as passing. Live service integrations remain outstanding.
- The local preflight ran with `--skip-database` and reported that `API_SIGNING_KEY` is not configured. It reported integration credentials as configured without displaying values; no provider calls were made. The user's `.env` was not modified. Configure a fresh random signing key locally before starting the API.
