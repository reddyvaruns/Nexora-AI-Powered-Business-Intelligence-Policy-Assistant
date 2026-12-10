import unittest
from unittest.mock import patch

from sqlglot import parse_one
import pandas as pd

from agents.sql_agent.insight_generator import generate_insights
from agents.sql_agent.sql_validator import validate_columns, validate_sql
from agents.sql_agent.database_changes import validate_change_request
from agents.sql_agent.database_operations import LOGICAL_PRIMARY_KEYS


class SQLColumnValidationTests(unittest.TestCase):
    def test_numeric_identifier_columns_are_not_business_measures(self):
        from agents.sql_agent.result_analyzer import metric_columns

        self.assertEqual(metric_columns(["customer_key", "product_number", "sales_amount"]), ["sales_amount"])
        self.assertEqual(metric_columns(["customer_key", "product_id"]), [])

    def test_accepts_a_column_on_an_allowlisted_table(self):
        query = parse_one("SELECT s.sales_amount FROM fact_sales AS s", read="postgres")
        self.assertIsNone(validate_columns(query, {"fact_sales": {"sales_amount", "order_date"}}))

    def test_rejects_a_column_not_in_the_actual_table_schema(self):
        query = parse_one("SELECT s.unknown_value FROM fact_sales AS s", read="postgres")
        error = validate_columns(query, {"fact_sales": {"sales_amount", "order_date"}})
        self.assertIn("does not exist", error)

    def test_rejects_sensitive_columns(self):
        query = parse_one("SELECT c.birthdate FROM dim_customers AS c", read="postgres")
        error = validate_columns(query, {"dim_customers": {"birthdate"}})
        self.assertIn("Sensitive column", error)

        for column in ("first_name", "last_name", "customer_number"):
            query = parse_one(f"SELECT c.{column} FROM dim_customers AS c", read="postgres")
            error = validate_columns(query, {"dim_customers": {column}})
            self.assertIn("Sensitive column", error)

    def test_rejects_ambiguous_unqualified_join_columns(self):
        query = parse_one(
            "SELECT customer_key FROM fact_sales JOIN dim_customers USING (customer_key)",
            read="postgres",
        )
        error = validate_columns(
            query,
            {"fact_sales": {"customer_key", "sales_amount"}, "dim_customers": {"customer_key"}},
        )
        self.assertIn("ambiguous", error)

    def test_accepts_a_selected_alias_in_order_by(self):
        query = parse_one(
            "SELECT SUM(sales_amount) AS revenue FROM fact_sales ORDER BY revenue DESC",
            read="postgres",
        )
        self.assertIsNone(validate_columns(query, {"fact_sales": {"sales_amount"}}))

    @patch("agents.sql_agent.sql_validator.describe_schema")
    @patch("agents.sql_agent.sql_validator.list_tables", return_value=["fact_sales"])
    def test_read_query_gets_a_row_limit(self, _tables, describe):
        describe.return_value = [{"table": "fact_sales", "columns": [{"name": "sales_amount"}]}]
        result = validate_sql("SELECT SUM(sales_amount) FROM fact_sales")
        self.assertTrue(result.ok, result.error)
        self.assertIn("LIMIT", result.sql)

    @patch("agents.sql_agent.sql_validator.describe_schema")
    @patch("agents.sql_agent.sql_validator.list_tables", return_value=["fact_sales"])
    def test_wildcards_are_blocked_but_count_star_is_allowed(self, _tables, describe):
        describe.return_value = [{"table": "fact_sales", "columns": [{"name": "sales_amount"}]}]
        self.assertIn("Wildcard", validate_sql("SELECT * FROM fact_sales").error)
        count = validate_sql("SELECT COUNT(*) AS rows FROM fact_sales")
        self.assertTrue(count.ok, count.error)

    @patch("agents.sql_agent.sql_validator.list_tables", return_value=["fact_sales"])
    def test_data_changing_statement_is_rejected(self, _tables):
        result = validate_sql("DELETE FROM fact_sales WHERE order_number = 'SO1'")
        self.assertFalse(result.ok)
        self.assertIn("Only SELECT", result.error)


class DeterministicInsightTests(unittest.TestCase):
    def test_category_summary_uses_values_without_causal_speculation(self):
        frame = pd.DataFrame({"category": ["Bikes", "Clothing"], "revenue": [100, 20]})

        answer = generate_insights("Revenue by category", "SELECT 1", frame, {})

        self.assertIn("Bikes", answer)
        self.assertIn("100.00", answer)
        self.assertNotIn("demand", answer.lower())

    def test_lowest_question_reports_the_minimum_not_the_maximum(self):
        frame = pd.DataFrame({"product_key": [10, 30, 20], "product_name": ["A", "B", "C"], "revenue": [100, 20, 5]})

        answer = generate_insights("Which product had the lowest revenue?", "SELECT 1", frame, {})

        self.assertIn("C", answer)
        self.assertIn("lowest revenue", answer)
        self.assertNotIn("had the highest", answer)


class DatabaseChangeApprovalTests(unittest.TestCase):
    def test_rejects_mass_delete_without_full_logical_key(self):
        error = validate_change_request(
            "delete", "fact_sales", {}, {},
            {"order_number", "product_key", "customer_key"},
            LOGICAL_PRIMARY_KEYS["fact_sales"],
        )
        self.assertIn("every primary key", error)

    def test_rejects_unapproved_table(self):
        error = validate_change_request("delete", "pg_catalog", {}, {"id": 1}, {"id"}, {"id"})
        self.assertIn("allowlist", error)

    def test_requires_primary_keys_for_fact_inserts(self):
        error = validate_change_request(
            "insert", "fact_sales", {"sales_amount": 10}, {},
            {"order_number", "product_key", "sales_amount"},
            LOGICAL_PRIMARY_KEYS["fact_sales"],
        )
        self.assertIn("logical primary key", error)
