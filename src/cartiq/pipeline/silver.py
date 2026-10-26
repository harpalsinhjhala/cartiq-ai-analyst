"""Silver layer: typed, cleaned, standardised and deduplicated data.

For each Bronze batch:
  1. trim text and turn empty strings into NULL
  2. cast to proper types with try_cast (bad values become NULL instead of crashing)
  3. rename columns where the source name is misleading
  4. add standardised / derived columns (table-specific)
  5. test every row against validation rules; rows that break any rule go to the
     `_rejects` table with the reason(s), and never reach Gold
  6. deduplicate on the primary key, keeping the most recently ingested row

Business decisions behind these rules are in docs/DATA_PROFILE.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

from cartiq.pipeline.tables import SourceTable

METADATA_COLUMNS = ("_ingested_at", "_source_file")

# Source orders up to this many minutes late are still flagged on time.
ON_TIME_GRACE_MINUTES = 5

EN_DASH = "–"
LESS_EQUAL = "≤"


@dataclass
class SilverResult:
    """Output of cleaning one Bronze batch."""

    valid: DataFrame
    rejects: DataFrame


# A rule is (reason text, condition that is TRUE for a bad row).
Rule = tuple[str, Column]


# ---------------------------------------------------------------------------
# Generic steps
# ---------------------------------------------------------------------------


def data_columns(df: DataFrame) -> list[str]:
    return [c for c in df.columns if c not in METADATA_COLUMNS]


def trim_and_nullify(df: DataFrame, columns: list[str]) -> DataFrame:
    """Trim whitespace, collapse repeated spaces, and turn '' into NULL."""
    for col in columns:
        cleaned = F.regexp_replace(F.trim(F.col(col)), r"\s+", " ")
        df = df.withColumn(col, F.when(cleaned == "", None).otherwise(cleaned))
    return df


def cast_columns(df: DataFrame, table: SourceTable) -> tuple[DataFrame, list[Rule]]:
    """try_cast typed columns and return a rule per column for unparseable values.

    Rules refer to the renamed column, because they are evaluated after renaming.
    """
    rules: list[Rule] = []
    for col, spark_type in table.column_types.items():
        raw_col = f"_raw_{col}"
        df = df.withColumn(raw_col, F.col(col)).withColumn(
            col, F.expr(f"try_cast(`{col}` AS {spark_type})")
        )
        new_name = table.renames.get(col, col)
        unparseable = F.col(raw_col).isNotNull() & F.col(new_name).isNull()
        rules.append((f"unparseable {new_name}", unparseable))
    return df, rules


def required_rules(table: SourceTable) -> list[Rule]:
    rules = []
    for col in table.required:
        name = table.renames.get(col, col)
        rules.append((f"missing {name}", F.col(name).isNull()))
    return rules


def foreign_key_rule(
    df: DataFrame, column: str, parent: DataFrame, parent_column: str
) -> tuple[DataFrame, Rule]:
    """Left-join the parent keys and flag rows whose key has no parent."""
    flag = f"_fk_ok_{column}"
    parent_keys = parent.select(F.col(parent_column).alias(column)).distinct()
    df = df.join(parent_keys.withColumn(flag, F.lit(True)), on=column, how="left")
    rule = (f"orphan {column}", F.col(column).isNotNull() & F.col(flag).isNull())
    return df, rule


def apply_rules(df: DataFrame, rules: list[Rule]) -> DataFrame:
    """Add `reject_reason`: all broken rules joined by '; ', or NULL if none."""
    reasons = F.array_compact(F.array(*[F.when(cond, F.lit(reason)) for reason, cond in rules]))
    return df.withColumn("reject_reason", F.when(F.size(reasons) > 0, F.concat_ws("; ", reasons)))


def deduplicate(df: DataFrame, keys: tuple[str, ...]) -> DataFrame:
    """Keep one row per key: the latest ingested (ties broken by file name)."""
    window = Window.partitionBy(*keys).orderBy(
        F.col("_ingested_at").desc(), F.col("_source_file").desc()
    )
    return df.withColumn("_rn", F.row_number().over(window)).filter("_rn = 1").drop("_rn")


# ---------------------------------------------------------------------------
# Table-specific standardisation and rules
# ---------------------------------------------------------------------------


def _ascii_label(col: str) -> Column:
    """'Morning (6–11)' -> 'Morning (6-11)', '≤10 min' -> '<=10 min'."""
    return F.regexp_replace(F.regexp_replace(F.col(col), EN_DASH, "-"), LESS_EQUAL, "<=")


def derive_customer(df: DataFrame) -> DataFrame:
    return (
        df.withColumn("pincode_valid", F.col("pincode").rlike(r"^[1-9][0-9]{5}$"))
        .withColumn("has_ordered", F.col("first_order_date").isNotNull())
        .withColumn(
            "registered_after_first_order",
            F.coalesce(F.col("registration_date") > F.col("first_order_date"), F.lit(False)),
        )
    )


def derive_orders(df: DataFrame) -> DataFrame:
    """Keep the original labels for display, add ASCII codes for filtering."""
    return (
        df.withColumn("day_part_label", F.col("day_part"))
        .withColumn("day_part", F.trim(F.regexp_extract("day_part", r"^([^(]+)", 1)))
        .withColumn("delivery_time_band_label", F.col("delivery_time_band"))
        .withColumn("delivery_time_band", _ascii_label("delivery_time_band"))
    )


def derive_inventory(df: DataFrame) -> DataFrame:
    return df.withColumn(
        "damage_exceeds_received", F.col("damaged_stock") > F.col("stock_received")
    )


def customer_rules() -> list[Rule]:
    return []


def product_rules() -> list[Rule]:
    return [
        ("price <= 0", F.col("price") <= 0),
        ("price > mrp", F.col("price") > F.col("mrp")),
        ("margin_pct outside 0-100", ~F.col("margin_pct").between(0, 100)),
        ("min_stock_level > max_stock_level", F.col("min_stock_level") > F.col("max_stock_level")),
    ]


def order_rules() -> list[Rule]:
    return [
        ("quantity <= 0", F.col("quantity") <= 0),
        ("negative order_total", F.col("order_total") < 0),
        ("negative gross_margin", F.col("gross_margin") < 0),
        ("negative delivery_minutes", F.col("delivery_minutes") < 0),
        ("negative distance_km", F.col("distance_km") < 0),
        ("order_hour outside 0-23", ~F.col("order_hour").between(0, 23)),
        ("rating outside 1-5", F.col("rating").isNotNull() & ~F.col("rating").between(1, 5)),
        ("is_on_time not 0/1", ~F.col("is_on_time").isin(0, 1)),
    ]


def inventory_rules() -> list[Rule]:
    return [
        ("negative stock_received", F.col("stock_received") < 0),
        ("negative damaged_stock", F.col("damaged_stock") < 0),
    ]


def marketing_rules() -> list[Rule]:
    return [
        ("negative impressions", F.col("impressions") < 0),
        ("negative clicks", F.col("clicks") < 0),
        ("negative conversions", F.col("conversions") < 0),
        ("negative spend", F.col("spend") < 0),
        ("negative revenue_generated", F.col("revenue_generated") < 0),
        ("clicks > impressions", F.col("clicks") > F.col("impressions")),
        ("conversions > clicks", F.col("conversions") > F.col("clicks")),
    ]


DERIVE: dict[str, Callable[[DataFrame], DataFrame]] = {
    "dim_customer": derive_customer,
    "fact_orders": derive_orders,
    "fact_inventory": derive_inventory,
}

TABLE_RULES: dict[str, Callable[[], list[Rule]]] = {
    "dim_customer": customer_rules,
    "dim_product": product_rules,
    "fact_orders": order_rules,
    "fact_inventory": inventory_rules,
    "fact_marketing": marketing_rules,
}

# child table -> list of (child column, parent table, parent column)
FOREIGN_KEYS: dict[str, list[tuple[str, str, str]]] = {
    "fact_orders": [
        ("customer_id", "dim_customer", "customer_id"),
        ("product_id", "dim_product", "product_id"),
    ],
    "fact_inventory": [("product_id", "dim_product", "product_id")],
}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def to_silver(
    bronze: DataFrame, table: SourceTable, parents: dict[str, DataFrame] | None = None
) -> SilverResult:
    """Clean one Bronze batch. `parents` holds Silver dimension tables for FK checks."""
    parents = parents or {}
    raw_cols = data_columns(bronze)

    df = bronze.withColumn("_raw_record", F.to_json(F.struct(*raw_cols)))
    df = trim_and_nullify(df, raw_cols)
    df, parse_rules = cast_columns(df, table)
    for old, new in table.renames.items():
        df = df.withColumnRenamed(old, new)
    df = DERIVE.get(table.name, lambda d: d)(df)

    rules = required_rules(table) + parse_rules + TABLE_RULES[table.name]()
    for child_col, parent_name, parent_col in FOREIGN_KEYS.get(table.name, []):
        df, fk_rule = foreign_key_rule(df, child_col, parents[parent_name], parent_col)
        rules.append(fk_rule)
    df = apply_rules(df, rules)

    helper_cols = [c for c in df.columns if c.startswith(("_raw_", "_fk_ok_"))]
    rejects = df.filter(F.col("reject_reason").isNotNull()).select(
        F.lit(table.name).alias("table_name"),
        "reject_reason",
        F.col("_raw_record").alias("raw_record"),
        "_source_file",
        "_ingested_at",
    )
    valid = df.filter(F.col("reject_reason").isNull()).drop("reject_reason", *helper_cols)
    return SilverResult(valid=deduplicate(valid, table.primary_key), rejects=rejects)
