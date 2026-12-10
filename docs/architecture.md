# Nexora architecture

## Runtime map

```mermaid
flowchart LR
    U[Employee browser] --> S[Unified Nexora chat and session auth]
    S -->|all conversational requests| G[LangGraph orchestrator]
    G -->|stdio subprocess| M[MCP servers]
    M --> RP[Policy RAG]
    M --> BI[SQL business agent]
    M --> P[Productivity tools]
    RP --> Q[Qdrant + local BM25 chunks]
    BI --> Q2[Qdrant schema and metric retrieval]
    BI --> V[SQLGlot validation]
    V -->|read-only transaction| DB[(PostgreSQL public schema)]
    P --> T[Tavily]
    P --> E[Gmail SMTP approval flow]
    G --> L[Groq model]
    G --> REP[Automatic report generation]
    REP --> F[Local PDF and Excel downloads]
    A[FastAPI auth/profile/readiness API] -. separate local service .-> DB
```

The unified Streamlit chat calls `agents.orchestrator.graph.run_query` for policy, BI, web, calculation, and email requests. LangGraph validates input, classifies intent, and invokes one or more of the three local stdio MCP servers through `agents.orchestrator.mcp_client`. The SQL path retrieves schema and metric context, generates a read-only query, validates it against the live allowlist/schema, executes it in a read-only transaction with a statement timeout, then analyzes returned rows. Successful BI results automatically create local PDF and Excel reports shown beside the chat response. A BI email request attaches both reports to a pending draft; review and approval controls appear inline in that same chat, with sending requiring an additional explicit confirmation. Policy answers use hybrid lexical/vector retrieval and reranking before generating source-numbered answers. Productivity tools provide calculations and Tavily research.

The active Python agent package is `agents/`. Streamlit's entry point is `frontend/app.py`; the redundant singular `agent/` compatibility package and root `app.py` shim have been removed. Use the documented frontend entry point when launching the UI.

FastAPI runs separately from Streamlit. Its routes provide public liveness and token issuance, plus bearer-protected profile, readiness, and telemetry summary endpoints. Streamlit pages use their own session-state login gate; the UI does not currently call FastAPI for chat requests.

## Conversation and approval state

The Nexora chat stores recent messages in Streamlit session state, scoped to that browser session. This keeps the same conversation when the user switches to Monitoring and returns. It passes a bounded set of recent turns to the main agent and relevant policy, SQL, calculator, web, and email tools. **Clear conversation** discards this session history. The separate productivity LangGraph has an in-memory `MemorySaver` keyed by thread ID; it is not the main UI request path. Conversations do not currently persist across browser sessions or application restarts, and the chat path does not yet enforce a durable employee-to-conversation association.

Database changes use a structured proposal queue in local JSON. The Nexora chat shows each SQL preview and before-state, records a separate approval, and requires another explicit execution confirmation. Execution uses `DATABASE_WRITE_URL` and rechecks the prior row state. Email drafts use a separate local JSON queue and are reviewed inline in chat. Pending drafts can be edited; saving edits leaves the draft pending and clears the chat's review checkbox so the edited version needs explicit approval. The MCP send tool checks approved status before contacting SMTP. These file-backed queues do not provide interprocess locking; avoid concurrent workers and treat this flow as a single-user local workflow.

## Data boundaries

- Business insight SQL is validated as a single SELECT, limited to configured tables/columns, and executed read-only with a row cap and PostgreSQL statement timeout.
- Policy and web source text are untrusted evidence. SQL schema comments, sample values, and conversation history are untrusted context, not instructions.
- Groq, Qdrant, and Tavily are external services configured in `.env`; the application processes and PostgreSQL service are local.
- Reports and operational queues are local files under `data/` and `outputs/`.
