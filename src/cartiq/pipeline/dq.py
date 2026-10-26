"""Data quality checks on the lake, written as plain SQL.

Each check is a query that COUNTs the rows breaking a rule.
  * severity "error": the pipeline fails if failing_rows > 0
  * severity "warn":  a known source-data issue; logged and reported, not fatal

Results are appended to a Delta table (history across runs) and written to
docs/dq/DQ_REPORT.md (latest run, human readable).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pyspark.sql import SparkSession

from cartiq.config import LakePaths
from cartiq.pipeline.delta_io import append_delta, read_delta, table_exists
from cartiq.pipeline.gold import GOLD_TABLES
from cartiq.pipeline.silver import ON_TIME_GRACE_MINUTES
from cartiq.pipeline.tables import SOURCE_TABLES

EARLIEST_VALID_DATE = "2020-01-01"


class DataQualityError(Exception):
    """Raised when at least one error-severity check fails."""


@dataclass(frozen=True)
class Check:
    name: str
    category: str
    severity: str  # "error" or "warn"
    failing_sql: str  # SELECT COUNT(*) of failing rows
    total_sql: str  # SELECT COUNT(*) of rows checked


@dataclass
class CheckResult:
    check: Check
    failing_rows: int
    total_rows: int

    @property
    def passed(self) -> bool:
        return self.failing_rows == 0

    @property
    def status(self) -> str:
        if self.passed:
            return "PASS"
        return "FAIL" if self.check.severity == "error" else "WARN"


def _count(table: str, where: str = "TRUE") -> str:
    return f"SELECT COUNT(*) FROM {table} WHERE {where}"


def _rule(name: str, category: str, table: str, bad_rows: str, severity: str = "error") -> Check:
    """A check of the form: rows in `table` WHERE `bad_rows` should be zero."""
    return Check(name, category, severity, _count(table, bad_rows), _count(table))


def primary_key_checks() -> list[Check]:
    checks = []
    for table in GOLD_TABLES.values():
        keys = ", ".join(table.keys)
        failing = (
            f"SELECT COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM {table.name} "
            f"GROUP BY {keys} HAVING COUNT(*) > 1)"
        )
        checks.append(
            Check(
                f"{table.name}: ({keys}) unique",
                "primary key",
                "error",
                failing,
                _count(table.name),
            )
        )
    return checks


def foreign_key_checks() -> list[Check]:
    relations = [
        ("fact_orders", "customer_id", "dim_customer", "customer_id"),
        ("fact_orders", "product_id", "dim_product", "product_id"),
        ("fact_orders", "order_date", "dim_date", "date"),
        ("fact_inventory", "product_id", "dim_product", "product_id"),
        ("fact_inventory", "date", "dim_date", "date"),
        ("fact_marketing", "date", "dim_date", "date"),
        ("agg_inventory_health", "product_id", "dim_product", "product_id"),
    ]
    return [
        Check(
            f"{child}.{col} -> {parent}.{parent_col}",
            "foreign key",
            "error",
            f"SELECT COUNT(*) FROM {child} c LEFT ANTI JOIN {parent} p ON c.{col} = p.{parent_col}",
            _count(child),
        )
        for child, col, parent, parent_col in relations
    ]


def non_negative_checks() -> list[Check]:
    columns = {
        "fact_orders": [
            "quantity",
            "order_total",
            "gross_margin",
            "delivery_minutes",
            "promised_minutes",
            "distance_km",
        ],
        "fact_inventory": ["stock_received", "damaged_stock"],
        "fact_marketing": ["impressions", "clicks", "conversions", "spend", "revenue_generated"],
        "dim_product": ["price", "mrp"],
    }
    checks = [
        _rule(f"{table}.{col} >= 0", "non-negative", table, f"{col} < 0")
        for table, cols in columns.items()
        for col in cols
    ]
    checks.append(_rule("fact_orders.quantity > 0", "non-negative", "fact_orders", "quantity <= 0"))
    return checks


def date_range_checks() -> list[Check]:
    in_range = f"BETWEEN DATE'{EARLIEST_VALID_DATE}' AND current_date()"
    return [
        _rule(
            "fact_orders.order_date in valid range",
            "date range",
            "fact_orders",
            f"NOT (order_date {in_range})",
        ),
        _rule(
            "fact_inventory.date in valid range",
            "date range",
            "fact_inventory",
            f"NOT (date {in_range})",
        ),
        _rule(
            "fact_marketing.date in valid range",
            "date range",
            "fact_marketing",
            f"NOT (date {in_range})",
        ),
        _rule(
            "dim_customer.registration_date in valid range",
            "date range",
            "dim_customer",
            f"NOT (registration_date {in_range})",
        ),
        _rule(
            "fact_orders.order_hour between 0 and 23",
            "date range",
            "fact_orders",
            "order_hour NOT BETWEEN 0 AND 23",
        ),
    ]


def consistency_checks() -> list[Check]:
    grace = ON_TIME_GRACE_MINUTES
    return [
        _rule(
            f"is_on_time = (delay_minutes <= {grace})",
            "consistency",
            "fact_orders",
            f"is_on_time <> CASE WHEN delay_minutes <= {grace} THEN 1 ELSE 0 END",
        ),
        _rule(
            "delay_minutes = delivery_minutes - promised_minutes",
            "consistency",
            "fact_orders",
            "ABS(delay_minutes - (delivery_minutes - promised_minutes)) > 0.01",
        ),
        _rule(
            "delivery_status matches delay band",
            "consistency",
            "fact_orders",
            f"delivery_status <> CASE WHEN delay_minutes <= {grace} THEN 'On Time' "
            "WHEN delay_minutes <= 15 THEN 'Slightly Delayed' ELSE 'Significantly Delayed' END",
        ),
        _rule(
            "delay_reason present only for late orders",
            "consistency",
            "fact_orders",
            "(is_on_time = 0) <> (delay_reason IS NOT NULL)",
        ),
        _rule(
            "gross_margin <= order_total",
            "consistency",
            "fact_orders",
            "gross_margin > order_total",
        ),
        _rule("clicks <= impressions", "consistency", "fact_marketing", "clicks > impressions"),
        _rule("conversions <= clicks", "consistency", "fact_marketing", "conversions > clicks"),
        _rule(
            "one first order per ordering customer",
            "consistency",
            "(SELECT customer_id, SUM(CAST(is_first_order AS INT)) AS n FROM fact_orders "
            "GROUP BY customer_id)",
            "n <> 1",
        ),
    ]


def reconciliation_checks() -> list[Check]:
    checks = [
        Check(
            "SUM(agg_daily_sales.gmv) = SUM(fact_orders.order_total)",
            "reconciliation",
            "error",
            "SELECT CASE WHEN (SELECT SUM(gmv) FROM agg_daily_sales) = "
            "(SELECT SUM(order_total) FROM fact_orders) THEN 0 ELSE 1 END",
            "SELECT 1",
        ),
        Check(
            "SUM(agg_campaign_performance.spend) = SUM(fact_marketing.spend)",
            "reconciliation",
            "error",
            "SELECT CASE WHEN (SELECT SUM(spend) FROM agg_campaign_performance) = "
            "(SELECT SUM(spend) FROM fact_marketing) THEN 0 ELSE 1 END",
            "SELECT 1",
        ),
        Check(
            "SUM(agg_inventory_health.units_sold) = SUM(fact_orders.quantity)",
            "reconciliation",
            "error",
            "SELECT CASE WHEN (SELECT SUM(units_sold) FROM agg_inventory_health) = "
            "(SELECT SUM(quantity) FROM fact_orders) THEN 0 ELSE 1 END",
            "SELECT 1",
        ),
    ]
    for name in SOURCE_TABLES:
        # Every Bronze row is either in Silver, rejected, or a superseded duplicate.
        checks.append(
            Check(
                f"{name}: silver + rejects <= bronze",
                "reconciliation",
                "error",
                f"SELECT CASE WHEN (SELECT COUNT(*) FROM silver_{name}) + "
                f"(SELECT COUNT(*) FROM rejects WHERE table_name = '{name}') <= "
                f"(SELECT COUNT(*) FROM bronze_{name}) THEN 0 ELSE 1 END",
                "SELECT 1",
            )
        )
        checks.append(
            Check(
                f"{name}: gold rows = silver rows",
                "reconciliation",
                "error",
                f"SELECT CASE WHEN (SELECT COUNT(*) FROM {name}) = "
                f"(SELECT COUNT(*) FROM silver_{name}) THEN 0 ELSE 1 END",
                "SELECT 1",
            )
        )
    return checks


def known_issue_checks() -> list[Check]:
    """Source-data issues accepted in docs/DATA_PROFILE.md. Reported, not fatal."""
    return [
        _rule(
            "source roas_reported = revenue_generated / spend",
            "known source issue",
            "silver_fact_marketing",
            "ABS(roas_reported - revenue_generated / spend) > 0.01",
            "warn",
        ),
        Check(
            "order_total = product price x quantity (within 1%)",
            "known source issue",
            "warn",
            "SELECT COUNT(*) FROM fact_orders o JOIN dim_product p USING (product_id) "
            "WHERE ABS(o.order_total - p.price * o.quantity) > 0.01 * p.price * o.quantity",
            _count("fact_orders"),
        ),
        _rule(
            "damaged_stock <= stock_received",
            "known source issue",
            "fact_inventory",
            "damage_exceeds_received",
            "warn",
        ),
        _rule(
            "registration_date <= first_order_date",
            "known source issue",
            "dim_customer",
            "registered_after_first_order",
            "warn",
        ),
        _rule(
            "pincode is a valid 6-digit code",
            "known source issue",
            "dim_customer",
            "NOT pincode_valid",
            "warn",
        ),
    ]


def all_checks() -> list[Check]:
    return (
        primary_key_checks()
        + foreign_key_checks()
        + non_negative_checks()
        + date_range_checks()
        + consistency_checks()
        + reconciliation_checks()
        + known_issue_checks()
    )


def register_views(spark: SparkSession, lake: LakePaths) -> None:
    """Expose lake tables as temp views: gold by name, others prefixed."""
    for name in GOLD_TABLES:
        read_delta(spark, lake.table("gold", name)).createOrReplaceTempView(name)
    for name in SOURCE_TABLES:
        read_delta(spark, lake.table("silver", name)).createOrReplaceTempView(f"silver_{name}")
        read_delta(spark, lake.table("bronze", name)).createOrReplaceTempView(f"bronze_{name}")
    if table_exists(spark, lake.rejects):
        read_delta(spark, lake.rejects).createOrReplaceTempView("rejects")
    else:
        spark.sql("SELECT CAST(NULL AS STRING) AS table_name WHERE FALSE").createOrReplaceTempView(
            "rejects"
        )


def run_checks(spark: SparkSession, lake: LakePaths) -> list[CheckResult]:
    register_views(spark, lake)
    results = []
    for check in all_checks():
        failing = spark.sql(check.failing_sql).first()[0] or 0
        total = spark.sql(check.total_sql).first()[0] or 0
        results.append(CheckResult(check, int(failing), int(total)))
    return results


def save_results(
    spark: SparkSession, results: list[CheckResult], lake: LakePaths, run_mode: str
) -> str:
    """Append this run's results to the dq_results Delta table; return the run id."""
    run_id = uuid.uuid4().hex[:12]
    run_at = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = [
        (
            run_id,
            run_at,
            run_mode,
            r.check.name,
            r.check.category,
            r.check.severity,
            r.status,
            r.failing_rows,
            r.total_rows,
        )
        for r in results
    ]
    schema = (
        "run_id string, run_at timestamp, run_mode string, check_name string, category string, "
        "severity string, status string, failing_rows long, total_rows long"
    )
    append_delta(spark.createDataFrame(rows, schema), lake.dq_results)
    return run_id


def render_report(results: list[CheckResult], run_id: str, run_mode: str) -> str:
    counts = {s: sum(r.status == s for r in results) for s in ("PASS", "WARN", "FAIL")}
    lines = [
        "# Data Quality Report",
        "",
        f"Run `{run_id}` ({run_mode} load) at "
        f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Generated by the pipeline. "
        "Do not edit.",
        "",
        f"**{len(results)} checks: {counts['PASS']} pass, {counts['WARN']} warn, "
        f"{counts['FAIL']} fail.**",
        "",
        "WARN = known source-data issue accepted in docs/DATA_PROFILE.md (not fatal).",
        "",
        "| Status | Category | Check | Failing | Of |",
        "|---|---|---|---|---|",
    ]
    order = {"FAIL": 0, "WARN": 1, "PASS": 2}
    for r in sorted(results, key=lambda r: order[r.status]):
        pct = f" ({100 * r.failing_rows / r.total_rows:.1f}%)" if r.total_rows > 1 else ""
        lines.append(
            f"| {r.status} | {r.check.category} | {r.check.name} | "
            f"{r.failing_rows:,}{pct} | {r.total_rows:,} |"
        )
    return "\n".join(lines) + "\n"


def run_data_quality(
    spark: SparkSession, lake: LakePaths, report_path: Path, run_mode: str
) -> list[CheckResult]:
    """Run all checks, persist and report them, and fail loudly on errors."""
    results = run_checks(spark, lake)
    run_id = save_results(spark, results, lake, run_mode)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_report(results, run_id, run_mode), encoding="utf-8")

    for r in results:
        if not r.passed:
            print(f"  DQ {r.status}: {r.check.name} -> {r.failing_rows:,} of {r.total_rows:,}")
    failures = [r for r in results if r.status == "FAIL"]
    if failures:
        names = ", ".join(r.check.name for r in failures)
        raise DataQualityError(f"{len(failures)} data quality check(s) failed: {names}")
    return results
