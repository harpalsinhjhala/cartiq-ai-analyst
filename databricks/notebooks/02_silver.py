# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Silver: clean, validate, MERGE
# MAGIC Reads only the Bronze rows added since the last run, using Delta **Change Data Feed**. It cleans them with the same `to_silver()` function used locally and MERGEs them into Silver on the primary key. Rejected rows are appended to `silver._rejects`.
# MAGIC
# MAGIC A small `_watermarks` table remembers the last Bronze version processed per table.

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

from delta.tables import DeltaTable
from pyspark.sql import functions as F

from cartiq.pipeline.silver import to_silver

WATERMARKS = uc("silver", "_watermarks")
spark.sql(f"CREATE TABLE IF NOT EXISTS {WATERMARKS} (table_name STRING, bronze_version BIGINT)")


def last_processed_version(table_name: str) -> int:
    version = spark.sql(
        f"SELECT max(bronze_version) FROM {WATERMARKS} WHERE table_name = '{table_name}'"
    ).first()[0]
    return -1 if version is None else version


def bronze_changes(table_name: str):
    """Return (rows to process, latest Bronze version)."""
    bronze = uc("bronze", table_name)
    spark.sql(f"ALTER TABLE {bronze} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
    latest = spark.sql(f"DESCRIBE HISTORY {bronze} LIMIT 1").first()["version"]
    start = last_processed_version(table_name) + 1
    if MODE == "full" or start == 0:
        return spark.table(bronze).drop("_rescued_data"), latest
    changes = (
        spark.read.option("readChangeFeed", "true")
        .option("startingVersion", start)
        .table(bronze)
        .filter("_change_type = 'insert'")
        .drop("_change_type", "_commit_version", "_commit_timestamp", "_rescued_data")
    )
    return changes, latest


def merge_into(df, target: str, keys: tuple[str, ...]) -> None:
    if MODE == "full" or not spark.catalog.tableExists(target):
        df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(target)
        return
    condition = " AND ".join(f"t.`{k}` = s.`{k}`" for k in keys)
    (
        DeltaTable.forName(spark, target)
        .alias("t")
        .merge(df.alias("s"), condition)
        .whenMatchedUpdateAll()
        .whenNotMatchedInsertAll()
        .execute()
    )


# COMMAND ----------

parents = {}
for name, spec in SOURCE_TABLES.items():  # dimensions first, for FK checks
    batch, latest_version = bronze_changes(name)
    result = to_silver(batch, spec, parents)
    merge_into(result.valid, uc("silver", name), spec.primary_key)
    (
        result.rejects.withColumn("_rejected_at", F.current_timestamp())
        .write.mode("append")
        .saveAsTable(uc("silver", "_rejects"))
    )
    spark.sql(f"INSERT INTO {WATERMARKS} VALUES ('{name}', {latest_version})")
    if name.startswith("dim_"):
        parents[name] = spark.table(uc("silver", name))
