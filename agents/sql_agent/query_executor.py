"""query_executor.py - run validated SQL in a read-only, time-limited transaction."""
import datetime
import decimal
import json
import os
import time
from dataclasses import dataclass

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database_operations import DB_SCHEMA, get_engine

load_dotenv()

TIMEOUT_S = int(os.getenv("SQL_QUERY_TIMEOUT_SECONDS", 30))
MAX_ROWS = int(os.getenv("SQL_MAX_ROWS", 1000))


class QueryExecutionError(Exception):
    """Database error message, suitable for feeding back to the SQL generator."""


@dataclass
class QueryResult:
    df: pd.DataFrame
    row_count: int
    truncated: bool
    elapsed_ms: int


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Decimal -> float, date objects -> datetime64 (needed for analysis/charts)."""
    for col in df.columns:
        s = df[col]
        if s.dtype != object or not s.notna().any():
            continue
        first = s.dropna().iloc[0]
        if isinstance(first, decimal.Decimal):
            df[col] = s.astype(float)
        elif isinstance(first, (datetime.date, datetime.datetime)):
            df[col] = pd.to_datetime(s, errors="coerce")
    return df


def execute_query(sql: str) -> QueryResult:
    start = time.perf_counter()
    schema = DB_SCHEMA.replace('"', '""')
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))  # must be the first statement
            conn.execute(text(f"SET LOCAL statement_timeout = {TIMEOUT_S * 1000}"))
            conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            df = pd.read_sql_query(text(sql), conn)
            conn.rollback()
    except SQLAlchemyError as e:
        raise QueryExecutionError(str(getattr(e, "orig", e)).strip()[:500]) from e
    df = _normalize(df)
    return QueryResult(
        df=df,
        row_count=len(df),
        truncated=len(df) >= MAX_ROWS,
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


def to_records(df: pd.DataFrame, limit: int | None = None) -> list[dict]:
    """JSON-safe list of row dicts (dates ISO, NaN -> null). Handy for MCP responses."""
    part = df.head(limit) if limit else df
    return json.loads(part.to_json(orient="records", date_format="iso"))
