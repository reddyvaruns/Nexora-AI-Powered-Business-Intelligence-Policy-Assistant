# Phase 1 database profile

The configured Nexora connection uses PostgreSQL's `public` schema and the same table names as the CSV stems. The row counts below describe the supplied CSV files; a live database connection is needed to verify current row counts and physical constraints.

| Table | Rows | Columns | Primary key |
| --- | ---: | ---: | --- |
| `dim_customers` | 18,484 | 10 | `customer_key` |
| `dim_products` | 295 | 11 | `product_key` |
| `fact_sales` | 60,398 | 9 | (`order_number`, `product_key`) |

## Relationships

- `fact_sales.customer_key` references `dim_customers.customer_key`.
- `fact_sales.product_key` references `dim_products.product_key`.
- Both dimension keys are unique, and the sales file contains zero orphan keys for either dimension.
- `order_number + product_key` is unique in the observed sales file and represents the sales line grain.
- The BI agent exposes these observed source keys as logical keys and adds the relationships to its schema context without altering the database. `scripts/ingest_csvs.py` adds physical PK/FK constraints when it creates a new schema from CSVs; because it refuses to replace existing tables, constraint presence in a pre-existing database must be verified separately.

## Observed measures and data quality

- `sales_amount` sum: 29,356,250.
- `quantity` sum: 60,423.
- Distinct `order_number` count: 27,659.
- Missing values: customer `country` 337, `gender` 15, `birthdate` 17; product `category`, `subcategory`, and `maintenance` 7 each; sales `order_date` 19.
- Dates are loaded as timestamp-compatible database values. Missing dates and attributes remain null.

There is no separate date dimension in the provided files. Date analysis can initially use `fact_sales.order_date`; a calendar dimension can be added once analytics requirements are implemented.
