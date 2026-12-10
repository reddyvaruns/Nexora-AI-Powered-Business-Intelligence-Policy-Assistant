"""Verify reviewed business reference values against the supplied CSV files."""
import json
from pathlib import Path

import pandas as pd

DATASET = Path(__file__).parent / "datasets" / "sql_golden.json"
ROOT = Path(__file__).resolve().parents[1]


def run() -> dict:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    sales = pd.read_csv(ROOT / "data/raw/fact_sales.csv")
    products = pd.read_csv(ROOT / "data/raw/dim_products.csv")
    actuals = {
        "total-revenue": {"revenue": int(sales["sales_amount"].sum())},
        "total-units": {"units_sold": int(sales["quantity"].sum())},
        "distinct-orders": {"orders": int(sales["order_number"].nunique())},
    }
    product_sales = sales.groupby("product_key", as_index=False).agg(total_sales=("sales_amount", "sum"))
    lowest = product_sales.sort_values(["total_sales", "product_key"]).iloc[0]
    product = products.loc[products["product_key"] == lowest["product_key"]].iloc[0]
    actuals["lowest-product-revenue"] = {
        "product_key": int(lowest["product_key"]),
        "product_number": str(product["product_number"]),
        "product_name": str(product["product_name"]),
        "total_sales": int(lowest["total_sales"]),
    }
    cases = [
        {"id": item["id"], "expected": item["expected"], "actual": actuals[item["id"]], "success": item["expected"] == actuals[item["id"]]}
        for item in data["cases"]
    ]
    return {
        "dataset": data["dataset"],
        "source": "provided CSV exports (not live PostgreSQL)",
        "accuracy": sum(case["success"] for case in cases) / len(cases) if cases else 0.0,
        "cases": cases,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
