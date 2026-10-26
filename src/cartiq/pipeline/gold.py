"""Gold layer: star schema and aggregate tables, built from Silver.

Every builder is a pure function: Silver DataFrame(s) in, Gold DataFrame out.
That keeps them easy to unit test, and the same functions are used for a full
rebuild and for an incremental refresh (where the input is filtered to the
customers / dates / months touched by the new batch).

Aggregates store only additive measures (sums and counts). Ratios such as AOV,
on-time % or ROAS are computed at query time by the semantic layer as
SUM(numerator) / SUM(denominator), so they stay correct at any grain.
"""

from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from cartiq.pipeline.tables import GOLD_TABLES, GoldTable  # noqa: F401  (re-exported)

# ---------------------------------------------------------------------------
# Dimensions
# ---------------------------------------------------------------------------


def build_dim_customer(customers: DataFrame) -> DataFrame:
    return customers.select(
        "customer_id",
        "city",
        "pincode",
        "pincode_valid",
        "customer_segment",
        "registration_date",
        "first_order_date",
        "has_ordered",
        "registered_after_first_order",
    )


def build_dim_product(products: DataFrame) -> DataFrame:
    discount_pct = F.round((F.col("mrp") - F.col("price")) / F.col("mrp") * 100, 2)
    return products.select(
        "product_id",
        "product_name",
        "category",
        "brand",
        "price",
        "mrp",
        discount_pct.cast("decimal(5,2)").alias("discount_pct"),
        "margin_pct",
        "shelf_life_days",
        "min_stock_level",
        "max_stock_level",
    )


def build_dim_date(spark: SparkSession, start: str, end: str) -> DataFrame:
    """One row per calendar day between start and end (inclusive)."""
    days = spark.sql(f"SELECT explode(sequence(DATE'{start}', DATE'{end}')) AS date")
    return (
        days.select(
            "date",
            F.year("date").alias("year"),
            F.quarter("date").alias("quarter"),
            F.month("date").alias("month"),
            F.date_format("date", "MMMM").alias("month_name"),
            F.date_format("date", "yyyy-MM").alias("year_month"),
            F.trunc("date", "month").alias("month_start"),
            F.weekofyear("date").alias("week_of_year"),
            F.dayofweek("date").alias("_dow_sun1"),
            F.date_format("date", "EEEE").alias("day_name"),
        )
        .select(
            "*",
            # Spark's dayofweek is Sunday=1; ISO style (Monday=1) is friendlier.
            (((F.col("_dow_sun1") + 5) % 7) + 1).alias("day_of_week"),
            F.col("_dow_sun1").isin(1, 7).alias("is_weekend"),
        )
        .drop("_dow_sun1")
    )


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


def build_fact_orders(orders: DataFrame) -> DataFrame:
    """Orders plus each customer's order sequence (1 = their first order).

    `orders` must contain *all* orders of every customer it includes, otherwise
    the sequence number would be wrong. The incremental refresh guarantees this.
    """
    seq_window = Window.partitionBy("customer_id").orderBy("order_date", "order_hour", "order_id")
    return orders.select(
        "order_id",
        "customer_id",
        "product_id",
        "order_date",
        "order_hour",
        "day_part",
        "day_part_label",
        "day_part_sort",
        "payment_method",
        "delivery_status",
        "delivery_status_sort",
        "is_on_time",
        "delay_reason",
        "promised_minutes",
        "delivery_minutes",
        "delay_minutes",
        "delivery_time_band",
        "delivery_time_band_label",
        "delivery_time_band_sort",
        "distance_km",
        "quantity",
        "order_total",
        "gross_margin",
        "rating",
        "feedback_category",
        "sentiment",
        F.row_number().over(seq_window).alias("customer_order_seq"),
    ).withColumn("is_first_order", F.col("customer_order_seq") == 1)


def build_fact_inventory(inventory: DataFrame) -> DataFrame:
    return inventory.select(
        "product_id", "date", "stock_received", "damaged_stock", "damage_exceeds_received"
    )


def build_fact_marketing(marketing: DataFrame) -> DataFrame:
    # roas_reported is intentionally not exposed: it does not equal revenue / spend.
    return marketing.select(
        "campaign_name",
        "date",
        "campaign_row_id",
        "channel",
        "target_audience",
        "impressions",
        "clicks",
        "conversions",
        "spend",
        "revenue_generated",
    )


# ---------------------------------------------------------------------------
# Aggregates (additive measures only)
# ---------------------------------------------------------------------------


def build_agg_daily_sales(fact_orders: DataFrame, dim_product: DataFrame) -> DataFrame:
    """Grain: order_date x product category."""
    joined = fact_orders.join(dim_product.select("product_id", "category"), "product_id")
    return joined.groupBy("order_date", "category").agg(
        F.count("*").alias("order_count"),
        F.sum("quantity").alias("units_sold"),
        F.sum("order_total").alias("gmv"),
        F.sum("gross_margin").alias("gross_margin"),
        F.sum("is_on_time").alias("on_time_orders"),
        F.sum("delivery_minutes").alias("total_delivery_minutes"),
        F.count("rating").alias("rated_orders"),
        F.sum("rating").alias("total_rating"),
        F.sum(F.col("is_first_order").cast("int")).alias("first_orders"),
    )


def build_agg_campaign_performance(fact_marketing: DataFrame) -> DataFrame:
    """Grain: campaign_name x calendar month."""
    return (
        fact_marketing.withColumn("year_month", F.date_format("date", "yyyy-MM"))
        .groupBy("campaign_name", "year_month")
        .agg(
            F.count("*").alias("active_days"),
            F.sum("impressions").alias("impressions"),
            F.sum("clicks").alias("clicks"),
            F.sum("conversions").alias("conversions"),
            F.sum("spend").alias("spend"),
            F.sum("revenue_generated").alias("revenue_generated"),
        )
    )


def build_agg_inventory_health(fact_inventory: DataFrame, fact_orders: DataFrame) -> DataFrame:
    """Grain: product x calendar month. Inbound, damage and units sold side by side."""
    inventory = (
        fact_inventory.withColumn("year_month", F.date_format("date", "yyyy-MM"))
        .groupBy("product_id", "year_month")
        .agg(
            F.sum("stock_received").alias("stock_received"),
            F.sum("damaged_stock").alias("damaged_stock"),
            F.count("*").alias("inventory_days"),
            F.sum(F.col("damage_exceeds_received").cast("int")).alias(
                "days_damage_exceeds_received"
            ),
        )
    )
    sales = (
        fact_orders.withColumn("year_month", F.date_format("order_date", "yyyy-MM"))
        .groupBy("product_id", "year_month")
        .agg(F.sum("quantity").alias("units_sold"))
    )
    return inventory.join(sales, ["product_id", "year_month"], "full_outer").fillna(
        0,
        subset=[
            "stock_received",
            "damaged_stock",
            "inventory_days",
            "days_damage_exceeds_received",
            "units_sold",
        ],
    )
