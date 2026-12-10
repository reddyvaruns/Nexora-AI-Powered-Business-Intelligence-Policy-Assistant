"""Profile supplied CSVs and load each one as a PostgreSQL table."""
import argparse
import re
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from database.connection import get_engine


def safe_identifier(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9_]", "_", value.lower()).strip("_")
    if not normalized or normalized[0].isdigit():
        normalized = f"table_{normalized}"
    return normalized[:63]


def ingest_directory(directory: Path, schema: str = "public") -> list[dict]:
    files = sorted(directory.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No CSV files found in {directory}")
    table_by_path = {}
    frames = {}
    for path in files:
        table = safe_identifier(path.stem)
        if table in frames:
            raise ValueError(f"CSV table-name collision: {table!r} is produced by multiple filenames.")
        table_by_path[path] = table
        frames[table] = pd.read_csv(path)
    _validate_sales_dimensions(frames)
    for frame in frames.values():
        for column in frame.columns:
            if column.endswith("_date") or column in {"birthdate", "order_date", "shipping_date", "due_date"}:
                frame[column] = pd.to_datetime(frame[column], errors="raise")
    engine = get_engine()
    results = []
    safe_schema = safe_identifier(schema)
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{safe_schema}"'))
            for path in files:
                table = table_by_path[path]
                frame = frames[table]
                frame.to_sql(table, connection, schema=safe_schema, if_exists="fail", index=False)
                results.append({
                    "source": path.name,
                    "table": f"{safe_schema}.{table}",
                    "rows": len(frame),
                    "columns": [{"name": str(name), "dtype": str(dtype), "nulls": int(frame[name].isna().sum())}
                                for name, dtype in frame.dtypes.items()],
                })
            _add_star_schema_constraints(connection, safe_schema, frames)
        return results
    finally:
        engine.dispose()


def _validate_sales_dimensions(frames: dict[str, pd.DataFrame]) -> None:
    """Validate observed keys before loading known Nexora sales tables."""
    customers = frames.get("dim_customers")
    products = frames.get("dim_products")
    sales = frames.get("fact_sales")
    if not all((customers is not None, products is not None, sales is not None)):
        return
    requirements = {
        "dim_customers": (customers, {"customer_key"}),
        "dim_products": (products, {"product_key"}),
        "fact_sales": (sales, {"customer_key", "product_key", "order_number"}),
    }
    for label, (frame, columns) in requirements.items():
        missing = columns.difference(frame.columns)
        if missing:
            raise ValueError(f"{label} is missing required relationship columns: {sorted(missing)}")
    for table, frame, key in (("dim_customers", customers, "customer_key"),
                              ("dim_products", products, "product_key")):
        if frame[key].isna().any() or frame[key].duplicated().any():
            raise ValueError(f"{table}.{key} must be non-null and unique")
    for key, dimension in (("customer_key", customers), ("product_key", products)):
        orphan_count = int((~sales[key].isin(dimension[key])).sum())
        if orphan_count:
            raise ValueError(f"fact_sales has {orphan_count} rows with unknown {key} values")
    if sales.duplicated(["order_number", "product_key"]).any():
        raise ValueError("fact_sales order_number + product_key must uniquely identify a sales line")


def _add_star_schema_constraints(connection, schema: str, frames: dict[str, pd.DataFrame]) -> None:
    if not all(name in frames for name in ("dim_customers", "dim_products", "fact_sales")):
        return
    statements = [
        f'ALTER TABLE "{schema}"."dim_customers" ADD CONSTRAINT pk_dim_customers PRIMARY KEY (customer_key)',
        f'ALTER TABLE "{schema}"."dim_products" ADD CONSTRAINT pk_dim_products PRIMARY KEY (product_key)',
        f'ALTER TABLE "{schema}"."fact_sales" ADD CONSTRAINT pk_fact_sales PRIMARY KEY (order_number, product_key)',
        f'ALTER TABLE "{schema}"."fact_sales" ADD CONSTRAINT fk_sales_customer FOREIGN KEY (customer_key) REFERENCES "{schema}"."dim_customers" (customer_key)',
        f'ALTER TABLE "{schema}"."fact_sales" ADD CONSTRAINT fk_sales_product FOREIGN KEY (product_key) REFERENCES "{schema}"."dim_products" (product_key)',
    ]
    for statement in statements:
        connection.execute(text(statement))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", nargs="?", type=Path, default=Path("data/raw"))
    parser.add_argument("--schema", default="public")
    args = parser.parse_args()
    for item in ingest_directory(args.directory, args.schema):
        print(f"{item['source']} -> {item['table']} ({item['rows']} rows)")
        for column in item["columns"]:
            print(f"  {column['name']}: {column['dtype']}, nulls={column['nulls']}")
