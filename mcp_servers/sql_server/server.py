"""MCP tools for read-only BI and approval-gated row changes."""
import os
from typing import Literal

from dotenv import load_dotenv
from mcp.server import MCPServer

from agents.sql_agent.agent import run_sql_agent
from agents.sql_agent.database_changes import execute_approved_change, propose_database_change
from agents.sql_agent.database_operations import describe_schema, list_tables
from agents.sql_agent.query_executor import execute_query, to_records
from agents.sql_agent.sql_validator import validate_sql

load_dotenv()
mcp = MCPServer("Nexora Business Intelligence")


@mcp.tool()
def get_business_insights(question: str, history: list[dict] | None = None) -> dict:
    """Answer business questions using allowlisted tables and read-only SQL."""
    return run_sql_agent(question, history=history)


@mcp.tool()
def get_database_schema() -> list[dict]:
    """Describe the configured analytics tables and their validated logical relationships."""
    return describe_schema(with_samples=False)


@mcp.tool()
def execute_read_query(sql: str) -> dict:
    """Validate and run one read-only SELECT against allowlisted tables; writes are rejected."""
    check = validate_sql(sql)
    if not check.ok:
        return {"success": False, "error": check.error, "sql": None, "rows": []}
    result = execute_query(check.sql)
    return {
        "success": True,
        "sql": check.sql,
        "row_count": result.row_count,
        "truncated": result.truncated,
        "elapsed_ms": result.elapsed_ms,
        "rows": to_records(result.df, 100),
    }


@mcp.tool()
def propose_risky_query(
    operation: Literal["insert", "update", "delete"],
    table_name: str,
    values: dict[str, str | int | float | bool | None],
    key: dict[str, str | int | float | bool | None] | None = None,
) -> dict:
    """Build a parameter-safe INSERT/UPDATE/DELETE preview. It never executes the query.

    UPDATE and DELETE require all logical primary key fields. The returned SQL and row
    preview must be shown to the user for explicit approval in the Nexora chat.
    """
    proposal = propose_database_change(operation, table_name, values, key or {})
    return {
        "proposal_id": proposal["id"],
        "status": proposal["status"],
        "operation": proposal["operation"],
        "table": proposal["table"],
        "generated_sql": proposal["sql_preview"],
        "before": proposal["before"],
        "proposed_values": proposal["values"],
        "approval_instructions": "Review this exact SQL and row preview in the Nexora chat before execution.",
    }


@mcp.tool()
def execute_approved_query(proposal_id: str) -> dict:
    """Execute only a proposal already approved in the Nexora chat."""
    approved_by = os.getenv("DEMO_USERNAME", "").strip()
    return execute_approved_change(proposal_id, approved_by)


if __name__ == "__main__":
    mcp.run(transport="stdio")
