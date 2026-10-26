"""Demonstrate an incremental (MERGE) load of one new day of orders.

    python -m cartiq.pipeline.incremental_demo

Runs in a separate lake folder (data/lake_demo) so the main lake is untouched:
  1. full load of data/raw into data/lake_demo
  2. build a "new day" file fact_orders_<next day>.csv containing:
       - 10 brand-new orders                     -> inserted
       - 1 correction to an existing order       -> updated in place (MERGE)
       - 1 exact duplicate of a new order        -> deduplicated
       - 1 order for a customer that doesn't exist -> rejected (orphan FK)
       - 1 order with negative quantity          -> rejected
  3. run the incremental pipeline on that file only
  4. print before/after evidence and write it to docs/dq/INCREMENTAL_DEMO.md
"""

from __future__ import annotations

import shutil
from datetime import timedelta

import pandas as pd
from delta.tables import DeltaTable
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from cartiq.config import DOCS_DIR, PROJECT_ROOT, RAW_DATA_DIR, LakePaths
from cartiq.pipeline.delta_io import read_delta
from cartiq.pipeline.run import run_full, run_incremental
from cartiq.pipeline.spark import get_spark

DEMO_LAKE = LakePaths(PROJECT_ROOT / "data" / "lake_demo")
LANDING_DIR = DEMO_LAKE.root / "landing"
OUTPUT_PATH = DOCS_DIR / "dq" / "INCREMENTAL_DEMO.md"
NEW_ORDERS = 10
SEED = 42


def build_new_day_file() -> tuple[pd.DataFrame, dict]:
    """Create the new-day CSV from real rows (so every value stays realistic)."""
    orders = pd.read_csv(RAW_DATA_DIR / "fact_orders.csv", dtype=str)
    customers = pd.read_csv(RAW_DATA_DIR / "dim_customer.csv", dtype=str)
    next_day = (pd.to_datetime(orders["order_date"]).max() + timedelta(days=1)).date().isoformat()

    # Brand-new orders: copies of random existing orders with a new id and date.
    new = orders.sample(NEW_ORDERS, random_state=SEED).copy()
    max_id = orders["order_id"].astype("int64").max()
    new["order_id"] = [str(max_id + i) for i in range(1, NEW_ORDERS + 1)]
    new["order_date"] = next_day

    # A correction: a 4-star Positive order re-sent as 5 stars.
    candidates = orders[(orders["rating"] == "4") & (orders["sentiment"] == "Positive")]
    correction = candidates.sample(1, random_state=SEED).copy()
    correction["rating"] = "5"

    duplicate = new.iloc[[0]].copy()

    orphan = new.iloc[[1]].copy()
    orphan["order_id"] = str(max_id + 1001)
    orphan["customer_id"] = "1"  # not in dim_customer
    assert "1" not in set(customers["customer_id"])

    negative = new.iloc[[2]].copy()
    negative["order_id"] = str(max_id + 1002)
    negative["quantity"] = "-2"

    batch = pd.concat([new, correction, duplicate, orphan, negative], ignore_index=True)
    facts = {
        "next_day": next_day,
        "corrected_order_id": int(correction["order_id"].iloc[0]),
        "file_rows": len(batch),
    }
    return batch, facts


def snapshot(spark: SparkSession, corrected_order_id: int, next_day: str) -> dict:
    gold_orders = read_delta(spark, DEMO_LAKE.table("gold", "fact_orders"))
    daily = read_delta(spark, DEMO_LAKE.table("gold", "agg_daily_sales"))
    rating = gold_orders.filter(F.col("order_id") == corrected_order_id).select("rating").first()
    return {
        "gold.fact_orders rows": gold_orders.count(),
        "max order_date": str(gold_orders.agg(F.max("order_date")).first()[0]),
        f"agg_daily_sales rows for {next_day}": daily.filter(
            F.col("order_date") == next_day
        ).count(),
        f"rating of order {corrected_order_id}": rating[0] if rating else None,
        "rejects rows": read_delta(spark, DEMO_LAKE.rejects).count(),
    }


def delta_history(spark: SparkSession, layer: str, table: str) -> list[str]:
    history = DeltaTable.forPath(spark, DEMO_LAKE.table(layer, table).as_posix()).history()
    rows = history.select("version", "operation", "operationMetrics").orderBy("version").collect()
    lines = []
    for row in rows:
        metrics = row["operationMetrics"] or {}
        keep = ("numTargetRowsInserted", "numTargetRowsUpdated", "numOutputRows")
        shown = ", ".join(f"{k}={metrics[k]}" for k in keep if k in metrics)
        lines.append(f"| {row['version']} | {row['operation']} | {shown} |")
    return lines


def main() -> None:
    if DEMO_LAKE.root.exists():
        shutil.rmtree(DEMO_LAKE.root)
    LANDING_DIR.mkdir(parents=True)
    spark = get_spark("cartiq-incremental-demo")
    try:
        print("Step 1: full load into the demo lake")
        run_full(spark, DEMO_LAKE, report_path=DEMO_LAKE.root / "DQ_REPORT_full.md")

        print("\nStep 2: build the new-day file")
        batch, facts = build_new_day_file()
        new_file = LANDING_DIR / f"fact_orders_{facts['next_day']}.csv"
        batch.to_csv(new_file, index=False)
        print(f"  wrote {new_file.name} with {facts['file_rows']} rows")

        before = snapshot(spark, facts["corrected_order_id"], facts["next_day"])

        print("\nStep 3: incremental load of that file only")
        run_incremental(spark, [new_file], DEMO_LAKE, DEMO_LAKE.root / "DQ_REPORT_incremental.md")

        after = snapshot(spark, facts["corrected_order_id"], facts["next_day"])
        rejects = (
            read_delta(spark, DEMO_LAKE.rejects)
            .filter(F.col("_source_file") == new_file.name)
            .select("reject_reason")
            .collect()
        )
        history = delta_history(spark, "silver", "fact_orders")
        report = render(facts, before, after, [r[0] for r in rejects], history, new_file.name)
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(report, encoding="utf-8")
        print("\n" + report)
    finally:
        spark.stop()


def render(facts, before, after, rejects, history, file_name) -> str:
    lines = [
        "# Incremental Load Demo",
        "",
        "Generated by `python -m cartiq.pipeline.incremental_demo`. Real output, not edited.",
        "",
        f"New file `{file_name}`: {facts['file_rows']} rows = {NEW_ORDERS} new orders, "
        "1 correction to an existing order, 1 exact duplicate, 1 orphan customer, "
        "1 negative quantity.",
        "",
        "## Before vs after",
        "",
        "| Measure | Before | After |",
        "|---|---|---|",
        *[f"| {k} | {before[k]} | {after[k]} |" for k in before],
        "",
        "## Rows rejected from this file",
        "",
        *[f"- {reason}" for reason in rejects],
        "",
        "## Delta history of silver.fact_orders",
        "",
        "Version 0 is the full load (WRITE); version 1 is the incremental MERGE.",
        "",
        "| Version | Operation | Metrics |",
        "|---|---|---|",
        *history,
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
