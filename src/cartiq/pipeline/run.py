"""Run the medallion pipeline: Bronze -> Silver -> Gold -> DQ.

Full rebuild from data/raw (default):
    python -m cartiq.pipeline.run

Incremental load of one or more new files (table taken from the file name prefix,
e.g. fact_orders_2024-11-05.csv -> fact_orders):
    python -m cartiq.pipeline.run --incremental path/to/fact_orders_2024-11-05.csv

Incremental mode never rebuilds whole tables. It appends to Bronze, MERGEs into
Silver and Gold, and recomputes only the aggregate rows (dates / months) that
the new batch touches.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Iterable
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from cartiq.config import DOCS_DIR, LAKE, RAW_DATA_DIR, LakePaths
from cartiq.pipeline import gold
from cartiq.pipeline.bronze import load_bronze
from cartiq.pipeline.delta_io import (
    append_delta,
    merge_delta,
    overwrite_delta,
    read_delta,
    table_exists,
)
from cartiq.pipeline.dq import run_data_quality
from cartiq.pipeline.silver import to_silver
from cartiq.pipeline.spark import get_spark
from cartiq.pipeline.tables import SOURCE_TABLES, SourceTable

DQ_REPORT_PATH = DOCS_DIR / "dq" / "DQ_REPORT.md"
DIMENSIONS = ("dim_customer", "dim_product")


# ---------------------------------------------------------------------------
# Bronze + Silver
# ---------------------------------------------------------------------------


def silver_parents(spark: SparkSession, lake: LakePaths) -> dict[str, DataFrame]:
    """Current Silver dimensions, used for foreign key checks on facts."""
    return {
        name: read_delta(spark, lake.table("silver", name))
        for name in DIMENSIONS
        if table_exists(spark, lake.table("silver", name))
    }


def ingest(
    spark: SparkSession, table: SourceTable, csv_path: Path, lake: LakePaths, mode: str
) -> tuple[DataFrame, DataFrame]:
    """Land one file in Bronze and clean it into Silver. Returns (valid batch, rejects)."""
    bronze_batch = load_bronze(spark, table, csv_path, lake, mode)
    result = to_silver(bronze_batch, table, silver_parents(spark, lake))
    # Cache: the batch is reused for the write, the counts and the Gold refresh.
    valid = result.valid.cache()
    target = lake.table("silver", table.name)
    if mode == "full":
        overwrite_delta(valid, target)
    else:
        merge_delta(spark, valid, target, table.primary_key)
    rejects = result.rejects.cache()
    print(
        f"  {table.name:<15} bronze {bronze_batch.count():>6,} | "
        f"silver {valid.count():>6,} | rejected {rejects.count():>4,}"
    )
    return valid, rejects


def write_rejects(rejects: list[DataFrame], lake: LakePaths, mode: str) -> None:
    combined = rejects[0]
    for df in rejects[1:]:
        combined = combined.unionByName(df)
    combined = combined.withColumn("_rejected_at", F.current_timestamp())
    if mode == "full":
        overwrite_delta(combined, lake.rejects)
    else:
        append_delta(combined, lake.rejects)


# ---------------------------------------------------------------------------
# Gold
# ---------------------------------------------------------------------------


def _silver(spark: SparkSession, lake: LakePaths, name: str) -> DataFrame:
    return read_delta(spark, lake.table("silver", name))


def _gold(spark: SparkSession, lake: LakePaths, name: str) -> DataFrame:
    return read_delta(spark, lake.table("gold", name))


def _gold_path(lake: LakePaths, name: str) -> Path:
    return lake.table("gold", name)


def build_dim_date_from_facts(spark: SparkSession, lake: LakePaths) -> DataFrame:
    """Calendar covering every date used by any fact or customer date."""
    dates = (
        _silver(spark, lake, "fact_orders")
        .select(F.col("order_date").alias("d"))
        .unionByName(_silver(spark, lake, "fact_inventory").select(F.col("date").alias("d")))
        .unionByName(_silver(spark, lake, "fact_marketing").select(F.col("date").alias("d")))
        .unionByName(
            _silver(spark, lake, "dim_customer").select(F.col("registration_date").alias("d"))
        )
    )
    bounds = dates.agg(F.min("d"), F.max("d")).first()
    # Start at Jan 1 of the first year so year-to-date comparisons work.
    start = bounds[0].replace(month=1, day=1).isoformat()
    return gold.build_dim_date(spark, start, bounds[1].isoformat())


def build_gold_full(spark: SparkSession, lake: LakePaths) -> None:
    """Rebuild every Gold table from Silver."""
    tables: dict[str, DataFrame] = {
        "dim_customer": gold.build_dim_customer(_silver(spark, lake, "dim_customer")),
        "dim_product": gold.build_dim_product(_silver(spark, lake, "dim_product")),
        "dim_date": build_dim_date_from_facts(spark, lake),
        "fact_orders": gold.build_fact_orders(_silver(spark, lake, "fact_orders")),
        "fact_inventory": gold.build_fact_inventory(_silver(spark, lake, "fact_inventory")),
        "fact_marketing": gold.build_fact_marketing(_silver(spark, lake, "fact_marketing")),
    }
    for name, df in tables.items():
        overwrite_delta(df, _gold_path(lake, name))

    fact_orders = _gold(spark, lake, "fact_orders")
    aggregates = {
        "agg_daily_sales": gold.build_agg_daily_sales(
            fact_orders, _gold(spark, lake, "dim_product")
        ),
        "agg_campaign_performance": gold.build_agg_campaign_performance(
            _gold(spark, lake, "fact_marketing")
        ),
        "agg_inventory_health": gold.build_agg_inventory_health(
            _gold(spark, lake, "fact_inventory"), fact_orders
        ),
    }
    for name, df in aggregates.items():
        overwrite_delta(df, _gold_path(lake, name))
    print(f"  gold: {len(tables) + len(aggregates)} tables rebuilt")


def _distinct_values(df: DataFrame, column: str) -> list:
    return [row[0] for row in df.select(column).distinct().collect() if row[0] is not None]


def _sql_in_list(values: Iterable) -> str:
    return ", ".join(f"'{v}'" for v in values)


def replace_rows(df: DataFrame, path: Path, column: str, values: list) -> None:
    """Atomically replace only the rows where `column` IN values (Delta replaceWhere)."""
    if not values:
        return
    (
        df.write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", f"{column} IN ({_sql_in_list(values)})")
        .save(path.as_posix())
    )


def refresh_gold_incremental(
    spark: SparkSession, lake: LakePaths, batches: dict[str, DataFrame]
) -> None:
    """Update Gold for just the keys touched by the new Silver batches."""
    for name in DIMENSIONS:
        if name in batches:
            builder = gold.build_dim_customer if name == "dim_customer" else gold.build_dim_product
            merge_delta(
                spark, builder(batches[name]), _gold_path(lake, name), gold.GOLD_TABLES[name].keys
            )

    affected_dates: set = set()
    affected_months: set = set()

    if "fact_orders" in batches:
        batch = batches["fact_orders"]
        gold_orders_path = _gold_path(lake, "fact_orders")
        # Rows being updated may move date/customer: include their old values too.
        previous = _gold(spark, lake, "fact_orders").join(
            batch.select("order_id"), "order_id", "left_semi"
        )
        customers = set(_distinct_values(batch, "customer_id"))
        customers |= set(_distinct_values(previous, "customer_id"))
        affected_dates |= set(_distinct_values(batch, "order_date"))
        affected_dates |= set(_distinct_values(previous, "order_date"))

        # Recompute the full order history of affected customers (order sequence).
        history = _silver(spark, lake, "fact_orders").filter(
            F.col("customer_id").isin(list(customers))
        )
        merge_delta(spark, gold.build_fact_orders(history), gold_orders_path, ("order_id",))
        print(f"  gold.fact_orders: merged history of {len(customers)} customer(s)")

    for name, builder in (
        ("fact_inventory", gold.build_fact_inventory),
        ("fact_marketing", gold.build_fact_marketing),
    ):
        if name in batches:
            merge_delta(
                spark, builder(batches[name]), _gold_path(lake, name), gold.GOLD_TABLES[name].keys
            )
            affected_months |= {
                d.strftime("%Y-%m") for d in _distinct_values(batches[name], "date")
            }

    overwrite_delta(build_dim_date_from_facts(spark, lake), _gold_path(lake, "dim_date"))

    fact_orders = _gold(spark, lake, "fact_orders")
    affected_months |= {d.strftime("%Y-%m") for d in affected_dates}

    if affected_dates:
        daily = gold.build_agg_daily_sales(
            fact_orders.filter(F.col("order_date").isin(list(affected_dates))),
            _gold(spark, lake, "dim_product"),
        )
        replace_rows(
            daily,
            _gold_path(lake, "agg_daily_sales"),
            "order_date",
            sorted(d.isoformat() for d in affected_dates),
        )

    if "fact_marketing" in batches:
        months = sorted(
            {d.strftime("%Y-%m") for d in _distinct_values(batches["fact_marketing"], "date")}
        )
        campaigns = gold.build_agg_campaign_performance(
            _gold(spark, lake, "fact_marketing").filter(
                F.date_format("date", "yyyy-MM").isin(months)
            )
        )
        replace_rows(campaigns, _gold_path(lake, "agg_campaign_performance"), "year_month", months)

    if affected_months:
        months = sorted(affected_months)
        in_month = lambda col: F.date_format(col, "yyyy-MM").isin(months)  # noqa: E731
        health = gold.build_agg_inventory_health(
            _gold(spark, lake, "fact_inventory").filter(in_month("date")),
            fact_orders.filter(in_month("order_date")),
        )
        replace_rows(health, _gold_path(lake, "agg_inventory_health"), "year_month", months)

    print(
        f"  gold aggregates refreshed for {len(affected_dates)} date(s), "
        f"{len(affected_months)} month(s)"
    )


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def run_full(
    spark: SparkSession,
    lake: LakePaths = LAKE,
    raw_dir: Path = RAW_DATA_DIR,
    report_path: Path = DQ_REPORT_PATH,
) -> None:
    print(f"Full load from {raw_dir} into {lake.root}")
    rejects = []
    for table in SOURCE_TABLES.values():  # dimensions first (FK checks need them)
        _, table_rejects = ingest(spark, table, raw_dir / table.source_file, lake, "full")
        rejects.append(table_rejects)
    write_rejects(rejects, lake, "full")
    build_gold_full(spark, lake)
    print("Data quality checks:")
    run_data_quality(spark, lake, report_path, "full")


def table_for_file(csv_path: Path) -> SourceTable:
    """fact_orders_2024-11-05.csv -> the fact_orders spec."""
    for name in sorted(SOURCE_TABLES, key=len, reverse=True):
        if csv_path.stem == name or csv_path.stem.startswith(name + "_"):
            return SOURCE_TABLES[name]
    raise ValueError(f"Cannot tell which table {csv_path.name} belongs to.")


def run_incremental(
    spark: SparkSession,
    files: list[Path],
    lake: LakePaths = LAKE,
    report_path: Path = DQ_REPORT_PATH,
) -> None:
    if not table_exists(spark, lake.table("gold", "fact_orders")):
        raise RuntimeError("No existing lake found. Run a full load first.")
    print(f"Incremental load of {len(files)} file(s) into {lake.root}")
    # Dimensions before facts, so new customers/products pass the FK checks.
    order = list(SOURCE_TABLES)
    files = sorted(files, key=lambda p: order.index(table_for_file(p).name))
    batches: dict[str, DataFrame] = {}
    rejects = []
    for csv_path in files:
        table = table_for_file(csv_path)
        valid, table_rejects = ingest(spark, table, csv_path, lake, "incremental")
        batches[table.name] = valid
        rejects.append(table_rejects)
    write_rejects(rejects, lake, "incremental")
    refresh_gold_incremental(spark, lake, batches)
    print("Data quality checks:")
    run_data_quality(spark, lake, report_path, "incremental")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CartIQ medallion pipeline.")
    parser.add_argument(
        "--incremental",
        nargs="+",
        type=Path,
        metavar="CSV",
        help="new file(s) to append/merge instead of a full rebuild",
    )
    parser.add_argument("--lake", type=Path, help="lake root folder (default: LAKE_DIR)")
    args = parser.parse_args()
    lake = LakePaths(args.lake.resolve()) if args.lake else LAKE

    started = time.perf_counter()
    spark = get_spark("cartiq-pipeline")
    try:
        if args.incremental:
            run_incremental(spark, args.incremental, lake)
        else:
            run_full(spark, lake)
    finally:
        spark.stop()
    print(f"Done in {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    main()
