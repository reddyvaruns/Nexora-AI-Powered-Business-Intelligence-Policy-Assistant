"""Approval-gated, structured row changes for the allowlisted business tables."""
import json
import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, and_, delete, insert, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.types import Boolean, Date, DateTime, Integer, Numeric

from monitoring.events import record_event
from .database_operations import (
    ALLOWED_TABLES,
    DB_SCHEMA,
    LOGICAL_PRIMARY_KEYS,
    get_engine,
    list_tables,
)

load_dotenv()

QUEUE = Path("outputs/approval_requests/database_changes.json")
AUDIT = Path("outputs/database_change_audit.jsonl")


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported value type: {type(value).__name__}")


def _coerce_values(table, values: dict) -> dict:
    converted = {}
    for column, value in values.items():
        column_type = table.c[column].type
        if value is None:
            converted[column] = None
        elif isinstance(column_type, DateTime) and isinstance(value, str):
            converted[column] = datetime.fromisoformat(value)
        elif isinstance(column_type, Date) and isinstance(value, str):
            converted[column] = date.fromisoformat(value)
        elif isinstance(column_type, Boolean) and isinstance(value, str):
            normalized = value.strip().lower()
            if normalized not in {"true", "false", "1", "0"}:
                raise ValueError(f"'{value}' is not a valid boolean for {column}.")
            converted[column] = normalized in {"true", "1"}
        elif isinstance(column_type, Integer) and isinstance(value, str):
            converted[column] = int(value)
        elif isinstance(column_type, Numeric) and isinstance(value, str):
            converted[column] = Decimal(value)
        else:
            converted[column] = value
    return converted


def _load_queue() -> list[dict]:
    return json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else []


def _save_queue(items: list[dict]) -> None:
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    temporary = QUEUE.with_suffix(".tmp")
    temporary.write_text(json.dumps(items, default=_json_default, indent=2), encoding="utf-8")
    temporary.replace(QUEUE)


def validate_change_request(
    operation: str,
    table: str,
    values: dict,
    key: dict,
    table_columns: set[str],
    primary_key: set[str],
) -> str | None:
    """Check a structured proposal before it is previewed or queued."""
    operation = operation.lower()
    if operation not in {"insert", "update", "delete"}:
        return "Only INSERT, UPDATE, and DELETE proposals are supported."
    if table not in ALLOWED_TABLES:
        return f"Table '{table}' is not in the database change allowlist."
    if set(values) - table_columns or set(key) - table_columns:
        return "The proposal contains a column that is not in the table schema."
    if any(isinstance(v, (dict, list, tuple, set)) for v in [*values.values(), *key.values()]):
        return "Only scalar column values are supported."
    if operation == "insert":
        if not values or key:
            return "INSERT requires column values and does not accept a key filter."
        if primary_key and not primary_key.issubset(values):
            return "INSERT must supply every logical primary key column."
    else:
        required_keys = primary_key
        if not required_keys or set(key) != required_keys:
            return "UPDATE and DELETE require equality values for every primary key column."
        if operation == "update" and not values:
            return "UPDATE requires at least one changed column."
        if operation == "update" and set(values) & required_keys:
            return "Primary key columns cannot be changed by this workflow."
    return None


def propose_database_change(
    operation: str,
    table_name: str,
    values: dict | None = None,
    key: dict | None = None,
    requested_by: str | None = None,
) -> dict:
    """Create a pending change with a before-state preview; never executes it."""
    values, key = values or {}, key or {}
    if table_name not in list_tables():
        raise ValueError(f"Table '{table_name}' is not available in {DB_SCHEMA}.")
    metadata = MetaData()
    engine = get_engine()
    table = Table(table_name, metadata, schema=DB_SCHEMA, autoload_with=engine)
    values = _coerce_values(table, values)
    key = _coerce_values(table, key)
    columns = set(table.c.keys())
    primary_key = LOGICAL_PRIMARY_KEYS.get(table_name, set())
    error = validate_change_request(operation, table_name, values, key, columns, primary_key)
    if error:
        raise ValueError(error)

    if operation.lower() == "insert":
        statement = insert(table).values(**values)
    else:
        predicate = and_(*(table.c[column] == value for column, value in key.items()))
        statement = (
            update(table).where(predicate).values(**values)
            if operation.lower() == "update"
            else delete(table).where(predicate)
        )
    sql_preview = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    before = []
    if operation.lower() in {"update", "delete"}:
        predicate = and_(*(table.c[column] == value for column, value in key.items()))
        with engine.connect() as connection:
            before = [dict(row) for row in connection.execute(select(table).where(predicate)).mappings()]
        if len(before) != 1:
            raise ValueError(f"Expected exactly one matching row; found {len(before)}.")
        before = json.loads(json.dumps(before, default=_json_default))
    elif operation.lower() == "insert":
        primary_key = LOGICAL_PRIMARY_KEYS.get(table_name, set())
        if primary_key:
            predicate = and_(*(table.c[column] == values[column] for column in primary_key))
            with engine.connect() as connection:
                if connection.execute(select(table).where(predicate).limit(1)).first():
                    raise ValueError("A row with this primary key already exists.")
        from .database_operations import LOGICAL_FOREIGN_KEYS

        for foreign_key in LOGICAL_FOREIGN_KEYS.get(table_name, []):
            local_cols = foreign_key["columns"]
            if all(column in values for column in local_cols):
                parent = Table(foreign_key["ref_table"], metadata, schema=DB_SCHEMA, autoload_with=engine)
                predicate = and_(
                    *(parent.c[ref] == values[local] for local, ref in zip(local_cols, foreign_key["ref_columns"]))
                )
                with engine.connect() as connection:
                    if not connection.execute(select(parent).where(predicate).limit(1)).first():
                        raise ValueError(f"Referenced {foreign_key['ref_table']} row does not exist.")

    configured_employee = os.getenv("DEMO_USERNAME", "").strip()
    actor = requested_by or configured_employee
    if not actor:
        raise RuntimeError("Employee identity is not configured; cannot create an approval proposal.")
    proposal = {
        "id": uuid.uuid4().hex,
        "operation": operation.lower(),
        "table": table_name,
        "values": values,
        "key": key,
        "before": before,
        "sql_preview": sql_preview,
        "requested_by": actor,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    queue = _load_queue()
    queue.append(proposal)
    _save_queue(queue)
    record_event("database_change_proposed", proposal_id=proposal["id"], operation=proposal["operation"], table=table_name, actor=proposal["requested_by"])
    return proposal


def list_pending_changes() -> list[dict]:
    return [item for item in _load_queue() if item["status"] == "pending"]


def list_database_changes(status: str | None = None) -> list[dict]:
    items = _load_queue()
    return [item for item in items if status is None or item["status"] == status]


def execute_approved_change(proposal_id: str, approved_by: str) -> dict:
    """Execute one previously approved structured proposal in a transaction."""
    queue = _load_queue()
    proposal = next((item for item in queue if item["id"] == proposal_id), None)
    if not proposal:
        raise ValueError("Change proposal was not found.")
    if proposal["status"] != "approved":
        raise ValueError("This change has not been explicitly approved.")
    configured_employee = os.getenv("DEMO_USERNAME", "").strip()
    if not configured_employee or not approved_by or approved_by != configured_employee:
        raise ValueError("Approval must be recorded for the configured employee.")
    write_url = os.getenv("DATABASE_WRITE_URL")
    if not write_url:
        raise RuntimeError("DATABASE_WRITE_URL is not configured; the read-only database role cannot execute changes.")

    from sqlalchemy import create_engine

    writer = create_engine(write_url, pool_pre_ping=True)
    metadata = MetaData()
    table = Table(proposal["table"], metadata, schema=DB_SCHEMA, autoload_with=writer)
    operation = proposal["operation"]
    values = _coerce_values(table, proposal["values"])
    key = _coerce_values(table, proposal["key"])
    predicate = and_(*(table.c[column] == value for column, value in key.items())) if key else None

    audit_record = {
        "proposal_id": proposal_id,
        "operation": operation,
        "table": proposal["table"],
        "approved_by": approved_by,
        "status": "execution_started",
        "at": datetime.now(timezone.utc).isoformat(),
    }
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT.open("a", encoding="utf-8") as audit_file:
        audit_file.write(json.dumps(audit_record, default=_json_default) + "\n")

    try:
        with writer.begin() as connection:
            if operation == "insert":
                row = dict(connection.execute(insert(table).values(**values).returning(table)).mappings().one())
            else:
                current = [dict(row) for row in connection.execute(select(table).where(predicate)).mappings()]
                current = json.loads(json.dumps(current, default=_json_default))
                if current != proposal["before"]:
                    raise RuntimeError("The target row changed after preview; create a new proposal.")
                if operation == "update":
                    result = connection.execute(
                        update(table).where(predicate).values(**values).returning(table)
                    )
                    row = dict(result.mappings().one())
                else:
                    result = connection.execute(delete(table).where(predicate).returning(table))
                    row = dict(result.mappings().one())
    except Exception as exc:
        failure = {**audit_record, "status": "failed", "error_type": type(exc).__name__, "at": datetime.now(timezone.utc).isoformat()}
        with AUDIT.open("a", encoding="utf-8") as audit_file:
            audit_file.write(json.dumps(failure, default=_json_default) + "\n")
        record_event("database_change_execution", proposal_id=proposal_id, operation=operation, table=proposal["table"], status="failed", error_type=type(exc).__name__)
        raise
    finally:
        writer.dispose()

    proposal["status"] = "executed"
    proposal["approved_by"] = approved_by
    proposal["result"] = row
    proposal["executed_at"] = datetime.now(timezone.utc).isoformat()
    _save_queue(queue)
    audit_record.update({"status": "executed", "affected_rows": 1, "at": proposal["executed_at"]})
    with AUDIT.open("a", encoding="utf-8") as audit_file:
        audit_file.write(json.dumps(audit_record, default=_json_default) + "\n")
    record_event("database_change_execution", proposal_id=proposal_id, operation=operation, table=proposal["table"], status="executed", actor=approved_by, affected_rows=1)
    return proposal


def approve_database_change(proposal_id: str, approved_by: str, confirmed: bool = False) -> dict:
    """Record a separate, explicit approval; execution is a distinct call."""
    if not confirmed:
        raise ValueError("Explicit confirmation is required to approve this change.")
    configured_employee = os.getenv("DEMO_USERNAME", "").strip()
    if not configured_employee or not approved_by or approved_by != configured_employee:
        raise ValueError("Approval must be recorded for the configured employee.")
    queue = _load_queue()
    proposal = next((item for item in queue if item["id"] == proposal_id), None)
    if not proposal or proposal["status"] != "pending":
        raise ValueError("Only a pending proposal can be approved.")
    proposal["status"] = "approved"
    proposal["approved_by"] = approved_by
    proposal["approved_at"] = datetime.now(timezone.utc).isoformat()
    _save_queue(queue)
    record_event("database_change_approved", proposal_id=proposal_id, operation=proposal["operation"], table=proposal["table"], actor=approved_by)
    return proposal
