"""database_operations.py - PostgreSQL connection and schema introspection."""
import os
from functools import lru_cache

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.types import String

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
DB_SCHEMA = os.getenv("DB_SCHEMA", "public")
SAMPLE_VALUES = 5
MAX_SAMPLE_CHARS = 40
ALLOWED_TABLES = tuple(
    name.strip()
    for name in os.getenv("SQL_ALLOWED_TABLES", "dim_customers,dim_products,fact_sales").split(",")
    if name.strip()
)
SENSITIVE_SAMPLE_COLUMNS = {"first_name", "last_name", "customer_number", "email", "phone"}
LOGICAL_PRIMARY_KEYS = {
    "dim_customers": {"customer_key"},
    "dim_products": {"product_key"},
    "fact_sales": {"order_number", "product_key"},
}
LOGICAL_FOREIGN_KEYS = {
    "fact_sales": [
        {"columns": ["customer_key"], "ref_table": "dim_customers", "ref_columns": ["customer_key"]},
        {"columns": ["product_key"], "ref_table": "dim_products", "ref_columns": ["product_key"]},
    ]
}


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is missing in .env")
    return create_engine(DATABASE_URL, pool_pre_ping=True)


def test_connection() -> bool:
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


def list_tables() -> list[str]:
    """Only expose the configured analytics table allowlist."""
    insp = inspect(get_engine())  # fresh inspector -> never stale
    available = (
        set(insp.get_table_names(schema=DB_SCHEMA))
        | set(insp.get_view_names(schema=DB_SCHEMA))
    )
    allowed = set(ALLOWED_TABLES)
    return sorted(available & allowed)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _samples(table: str, column: str) -> list[str]:
    """A few distinct values from a text column (cheap: samples 1000 rows only)."""
    sql = (
        f"SELECT DISTINCT {_q(column)} FROM "
        f"(SELECT {_q(column)} FROM {_q(DB_SCHEMA)}.{_q(table)} "
        f"WHERE {_q(column)} IS NOT NULL LIMIT 1000) s LIMIT {SAMPLE_VALUES}"
    )
    try:
        with get_engine().connect() as conn:
            return [str(r[0])[:MAX_SAMPLE_CHARS] for r in conn.execute(text(sql))]
    except Exception:
        return []


def describe_table(table: str, with_samples: bool = True) -> dict:
    insp = inspect(get_engine())
    pk = set(insp.get_pk_constraint(table, schema=DB_SCHEMA).get("constrained_columns") or [])
    pk.update(LOGICAL_PRIMARY_KEYS.get(table, set()))
    columns = []
    for c in insp.get_columns(table, schema=DB_SCHEMA):
        col = {
            "name": c["name"],
            "type": str(c["type"]),
            "pk": c["name"] in pk,
            "comment": c.get("comment"),
            "samples": [],
        }
        if (
            with_samples
            and isinstance(c["type"], String)
            and c["name"].lower() not in SENSITIVE_SAMPLE_COLUMNS
        ):
            col["samples"] = _samples(table, c["name"])
        columns.append(col)
    try:
        comment = insp.get_table_comment(table, schema=DB_SCHEMA).get("text")
    except Exception:
        comment = None
    fks = [
        {
            "columns": fk["constrained_columns"],
            "ref_table": fk["referred_table"],
            "ref_columns": fk["referred_columns"],
        }
        for fk in insp.get_foreign_keys(table, schema=DB_SCHEMA)
    ]
    existing = {(tuple(fk["columns"]), fk["ref_table"]) for fk in fks}
    fks.extend(
        fk for fk in LOGICAL_FOREIGN_KEYS.get(table, [])
        if (tuple(fk["columns"]), fk["ref_table"]) not in existing
    )
    return {"table": table, "comment": comment, "columns": columns, "foreign_keys": fks}


def describe_schema(with_samples: bool = True) -> list[dict]:
    return [describe_table(t, with_samples) for t in list_tables()]
