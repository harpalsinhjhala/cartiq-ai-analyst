"""The SQL validator is the main safety barrier, so it gets the most cases."""

import pytest

from cartiq.guardrails.sql_validator import SQLValidationError, validate_sql
from cartiq.semantic.model import load_semantic_model

MODEL = load_semantic_model()


def check(sql: str):
    return validate_sql(sql, MODEL.schema(), MODEL.sensitive_columns)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM fact_orders",
        "DROP TABLE fact_orders",
        "UPDATE fact_orders SET rating = 5",
        "INSERT INTO dim_product SELECT * FROM dim_product",
        "CREATE TABLE x AS SELECT * FROM dim_product",
        "COPY fact_orders TO 'x.csv'",
        "SET enable_external_access = true",
        "SELECT 1; DROP TABLE fact_orders",
        "this is not sql",
    ],
)
def test_only_a_single_select_is_allowed(sql):
    with pytest.raises(SQLValidationError):
        check(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('secrets.csv')",
        "SELECT * FROM 'secrets.csv'",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM duckdb_settings()",
        "SELECT getenv('API_KEY')",
        "SELECT order_id FROM fact_orders WHERE order_id IN (SELECT id FROM passwords)",
        "WITH a AS (SELECT * FROM passwords) SELECT * FROM a",
    ],
)
def test_only_semantic_layer_tables_are_allowed(sql):
    with pytest.raises(SQLValidationError):
        check(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT customer_id FROM fact_orders",
        "SELECT * FROM dim_customer",
        "SELECT d FROM dim_customer d",
        "SELECT customer_id AS x FROM fact_orders LIMIT 500",
        "WITH a AS (SELECT customer_id AS c FROM fact_orders) SELECT c FROM a",
        "SELECT MIN(customer_id) FROM dim_customer",
        "SELECT STRING_AGG(pincode, ',') FROM dim_customer LIMIT 1",
        "WITH a AS (SELECT customer_id AS c FROM fact_orders) SELECT LIST(c) FROM a LIMIT 1",
        "SELECT COLUMNS('cust.*') FROM dim_customer LIMIT 5",
        "SELECT city FROM dim_customer UNION ALL SELECT pincode FROM dim_customer",
    ],
)
def test_customer_level_data_cannot_be_listed(sql):
    with pytest.raises(SQLValidationError):
        check(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(DISTINCT customer_id) FROM fact_orders",
        "SELECT customer_id, SUM(order_total) FROM fact_orders GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
        "SELECT city, COUNT(*) FROM dim_customer GROUP BY city",
        "WITH a AS (SELECT customer_id, COUNT(*) AS n FROM fact_orders GROUP BY 1) "
        "SELECT n, COUNT(*) FROM a GROUP BY n",
        "SELECT date, COUNT(*) FROM dim_date JOIN fact_orders ON date = order_date GROUP BY date",
    ],
)
def test_normal_analytics_queries_pass(sql):
    assert check(sql).sql


def test_a_missing_or_large_limit_is_replaced():
    assert "LIMIT 1000" in check("SELECT order_id FROM fact_orders").sql
    assert "LIMIT 1000" in check("SELECT order_id FROM fact_orders LIMIT 99999").sql
    assert "LIMIT 5" in check("SELECT order_id FROM fact_orders LIMIT 5").sql


def test_used_tables_are_reported():
    sql = "SELECT category FROM fact_orders JOIN dim_product USING (product_id)"
    assert check(sql).tables == ("dim_product", "fact_orders")
