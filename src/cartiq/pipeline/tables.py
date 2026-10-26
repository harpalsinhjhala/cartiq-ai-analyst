"""One place that describes every source table: file name, key and column types.

Bronze, Silver, DQ and the incremental loader all read from these specs, so adding
a new source table means adding one entry here plus its cleaning rules in silver.py.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceTable:
    """A raw CSV source and how its Silver version is typed and keyed."""

    name: str
    # Silver primary key (after renames). Used for dedup and MERGE.
    primary_key: tuple[str, ...]
    # Raw column -> Spark SQL type in Silver. Columns not listed stay strings.
    column_types: dict[str, str]
    # Raw column -> new Silver name.
    renames: dict[str, str]
    # Columns that must be present and parseable, else the row is rejected.
    required: tuple[str, ...]

    @property
    def source_file(self) -> str:
        return f"{self.name}.csv"


MONEY = "decimal(12,2)"

DIM_CUSTOMER = SourceTable(
    name="dim_customer",
    primary_key=("customer_id",),
    column_types={
        "customer_id": "bigint",
        "registration_date": "date",
        "first_order_date": "date",
    },
    renames={},
    required=("customer_id", "city", "registration_date", "customer_segment"),
)

DIM_PRODUCT = SourceTable(
    name="dim_product",
    primary_key=("product_id",),
    column_types={
        "product_id": "bigint",
        "price": MONEY,
        "mrp": MONEY,
        "margin_pct": "decimal(5,2)",
        "shelf_life_days": "int",
        "min_stock_level": "int",
        "max_stock_level": "int",
    },
    renames={},
    required=("product_id", "product_name", "category", "price", "mrp", "margin_pct"),
)

FACT_ORDERS = SourceTable(
    name="fact_orders",
    primary_key=("order_id",),
    column_types={
        "order_id": "bigint",
        "customer_id": "bigint",
        "product_id": "bigint",
        "order_date": "date",
        "order_hour": "int",
        "day_part_sort": "int",
        "delivery_status_sort": "int",
        "is_on_time": "int",
        "promised_minutes": "double",
        "delivery_minutes": "double",
        "delivery_time_band_sort": "int",
        "delay_minutes": "double",
        "distance_km": "double",
        "quantity": "int",
        "order_total": MONEY,
        "gross_margin": MONEY,
        "rating": "int",
    },
    renames={},
    required=(
        "order_id",
        "customer_id",
        "product_id",
        "order_date",
        "order_hour",
        "quantity",
        "order_total",
        "gross_margin",
        "is_on_time",
        "delivery_minutes",
        "promised_minutes",
    ),
)

FACT_INVENTORY = SourceTable(
    name="fact_inventory",
    primary_key=("product_id", "date"),
    column_types={
        "product_id": "bigint",
        "date": "date",
        "stock_received": "int",
        "damaged_stock": "int",
    },
    renames={},
    required=("product_id", "date", "stock_received", "damaged_stock"),
)

FACT_MARKETING = SourceTable(
    name="fact_marketing",
    # campaign_id is unique per row (a row id), so the real key is campaign + day.
    primary_key=("campaign_name", "date"),
    column_types={
        "campaign_id": "bigint",
        "date": "date",
        "impressions": "bigint",
        "clicks": "bigint",
        "conversions": "bigint",
        "spend": MONEY,
        "revenue_generated": MONEY,
        "roas": "decimal(6,2)",
    },
    # Source ROAS does not equal revenue / spend (see docs/DATA_PROFILE.md 3.2).
    renames={"campaign_id": "campaign_row_id", "roas": "roas_reported"},
    required=("campaign_name", "date", "impressions", "clicks", "conversions", "spend"),
)

# Dimensions first: Silver fact validation checks foreign keys against them.
SOURCE_TABLES: dict[str, SourceTable] = {
    t.name: t for t in (DIM_CUSTOMER, DIM_PRODUCT, FACT_ORDERS, FACT_INVENTORY, FACT_MARKETING)
}


@dataclass(frozen=True)
class GoldTable:
    """A Gold table and its primary key (its grain)."""

    name: str
    keys: tuple[str, ...]


# Kept here (not in gold.py) so the serving layer can list tables without PySpark.
GOLD_TABLES: dict[str, GoldTable] = {
    t.name: t
    for t in (
        GoldTable("dim_customer", ("customer_id",)),
        GoldTable("dim_product", ("product_id",)),
        GoldTable("dim_date", ("date",)),
        GoldTable("fact_orders", ("order_id",)),
        GoldTable("fact_inventory", ("product_id", "date")),
        GoldTable("fact_marketing", ("campaign_name", "date")),
        GoldTable("agg_daily_sales", ("order_date", "category")),
        GoldTable("agg_campaign_performance", ("campaign_name", "year_month")),
        GoldTable("agg_inventory_health", ("product_id", "year_month")),
    )
}
