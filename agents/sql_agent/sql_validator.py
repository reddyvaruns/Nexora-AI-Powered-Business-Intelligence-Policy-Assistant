"""sql_validator.py - static safety checks before any query touches the database."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv
from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

from .database_operations import DB_SCHEMA, describe_schema, list_tables

load_dotenv()

MAX_ROWS = int(os.getenv("SQL_MAX_ROWS", 1000))

ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
# getattr-guarded: node names differ slightly between sqlglot versions
_FORBIDDEN = (
    "Insert", "Update", "Delete", "Drop", "Create", "Alter", "AlterTable", "Command",
    "Merge", "TruncateTable", "Into", "Lock", "Set", "Copy", "Grant", "Revoke", "Use",
    "Transaction", "Commit", "Rollback",
)
FORBIDDEN_NODES = tuple(getattr(exp, n) for n in _FORBIDDEN if hasattr(exp, n))
BLOCKED_PREFIXES = ("pg_", "lo_", "dblink")
BLOCKED_FUNCS = {
    "set_config", "query_to_xml", "table_to_xml", "database_to_xml", "cursor_to_xml",
    "nextval", "setval", "pg_notify", "lo_import", "lo_export", "to_json", "to_jsonb",
    "row_to_json", "json_agg", "jsonb_agg", "json_build_object", "jsonb_build_object",
    "json_object_agg", "jsonb_object_agg",
}
SENSITIVE_COLUMNS = {
    "email", "email_address", "phone", "phone_number", "mobile", "birthdate",
    "date_of_birth", "ssn", "social_security_number", "gender", "password",
    "api_key", "secret", "street_address", "home_address", "first_name",
    "last_name", "customer_number",
}


@dataclass
class ValidationResult:
    ok: bool
    sql: str = ""
    error: str = ""


def _fail(msg: str) -> ValidationResult:
    return ValidationResult(False, error=msg)


def validate_columns(tree: exp.Expression, table_columns: dict[str, set[str]]) -> str | None:
    """Validate column references against actual columns in allowlisted tables."""
    table_aliases: dict[str, str] = {}
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if name in table_columns:
            table_aliases[(table.alias or name).lower()] = name
    cte_names = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    projection_aliases = {item.alias.lower() for item in tree.find_all(exp.Alias) if item.alias}
    referenced = set(table_aliases.values())
    for column in tree.find_all(exp.Column):
        name = column.name.lower()
        qualifier = (column.table or "").lower()
        if name == "*":
            continue
        if name in SENSITIVE_COLUMNS:
            return f"Sensitive column '{column.name}' is not available through business insights."
        if not qualifier and name in projection_aliases:
            continue
        if qualifier in cte_names:
            continue
        if qualifier:
            table_name = table_aliases.get(qualifier)
            if table_name and name not in table_columns[table_name]:
                return f"Column '{column.name}' does not exist on table '{table_name}'."
            if not table_name and not cte_names:
                return f"Column qualifier '{column.table}' is not an allowed table alias."
            continue
        matches = [table for table in referenced if name in table_columns[table]]
        if len(matches) == 0 and not cte_names:
            return f"Column '{column.name}' is not present in the referenced tables."
        if len(matches) > 1:
            return f"Column '{column.name}' is ambiguous; qualify it with a table alias."
    return None


def validate_sql(sql: str) -> ValidationResult:
    """Returns the normalized SQL (with an enforced LIMIT) or the reason it was rejected."""
    sql = (sql or "").strip()
    if not sql:
        return _fail("Empty query.")
    try:
        statements = [s for s in parse(sql, read="postgres") if s is not None]
    except SqlglotError as e:
        return _fail(f"Syntax error: {str(e)[:300]}")
    if len(statements) != 1:
        return _fail("Exactly one SQL statement is allowed.")

    tree = statements[0]
    if not isinstance(tree, ALLOWED_ROOTS):
        return _fail("Only SELECT queries are allowed.")
    for star in tree.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            return _fail("Wildcard column access is disabled. Select only the columns required for the business question.")
    if tree.find(*FORBIDDEN_NODES):
        return _fail("Data-changing, locking or session statements are not allowed.")

    for fn in tree.find_all(exp.Func):
        name = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).lower()
        if name.startswith(BLOCKED_PREFIXES) or name in BLOCKED_FUNCS:
            return _fail(f"Function '{name}' is not allowed.")

    real = {t.lower() for t in list_tables()}
    ctes = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        name = t.name.lower()
        if not name:  # table-valued function such as generate_series()
            continue
        schema = (t.db or "").lower()
        if schema and schema != DB_SCHEMA.lower():
            return _fail(f"Schema '{t.db}' is not allowed; use only '{DB_SCHEMA}'.")
        if name in ctes and not schema:
            continue
        if name not in real:
            return _fail(f"Table '{t.name}' does not exist. Available: {', '.join(sorted(real))}")

    schema = {item["table"].lower(): {col["name"].lower() for col in item["columns"]}
              for item in describe_schema(with_samples=False)}
    column_error = validate_columns(tree, schema)
    if column_error:
        return _fail(column_error)

    limit = tree.args.get("limit")
    if limit is None:
        tree = tree.limit(MAX_ROWS)
    else:
        val = limit.expression
        if isinstance(val, exp.Literal) and val.is_int and int(val.name) > MAX_ROWS:
            tree = tree.limit(MAX_ROWS)

    return ValidationResult(True, sql=tree.sql(dialect="postgres", comments=False))
