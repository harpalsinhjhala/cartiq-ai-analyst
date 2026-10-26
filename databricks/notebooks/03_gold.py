# Databricks notebook source
# MAGIC %md
# MAGIC # 03 · Gold star schema
# MAGIC Builds the star schema and aggregates with the same pure functions as `src/cartiq/pipeline/gold.py`.
# MAGIC For simplicity this notebook rebuilds Gold from Silver, which takes seconds at this size. The local `run.py` shows the incremental version: recompute only the affected dates and months, then MERGE / `replaceWhere`.

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

from pyspark.sql import functions as F

from cartiq.pipeline import gold

silver = {name: spark.table(uc("silver", name)) for name in SOURCE_TABLES}

all_dates = (
    silver["fact_orders"]
    .select(F.col("order_date").alias("d"))
    .union(silver["fact_inventory"].select("date"))
    .union(silver["fact_marketing"].select("date"))
    .union(silver["dim_customer"].select("registration_date"))
)
first_day, last_day = all_dates.agg(F.min("d"), F.max("d")).first()
calendar_start = first_day.replace(month=1, day=1).isoformat()


def save(df, name: str) -> None:
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(uc("gold", name))


save(gold.build_dim_customer(silver["dim_customer"]), "dim_customer")
save(gold.build_dim_product(silver["dim_product"]), "dim_product")
save(gold.build_dim_date(spark, calendar_start, last_day.isoformat()), "dim_date")
save(gold.build_fact_orders(silver["fact_orders"]), "fact_orders")
save(gold.build_fact_inventory(silver["fact_inventory"]), "fact_inventory")
save(gold.build_fact_marketing(silver["fact_marketing"]), "fact_marketing")

# COMMAND ----------

orders = spark.table(uc("gold", "fact_orders"))
save(gold.build_agg_daily_sales(orders, spark.table(uc("gold", "dim_product"))), "agg_daily_sales")
save(
    gold.build_agg_campaign_performance(spark.table(uc("gold", "fact_marketing"))),
    "agg_campaign_performance",
)
save(
    gold.build_agg_inventory_health(spark.table(uc("gold", "fact_inventory")), orders),
    "agg_inventory_health",
)

# Compact small files and co-locate rows by the most common filter column.
spark.sql(f"OPTIMIZE {uc('gold', 'fact_orders')} ZORDER BY (order_date)")
