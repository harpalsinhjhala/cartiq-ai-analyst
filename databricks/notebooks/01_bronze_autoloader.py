# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Bronze with Auto Loader
# MAGIC **Auto Loader** (`cloudFiles`) watches `landing/<table>/` and ingests only files it has not seen before. It records processed files in a checkpoint, so incremental loading is built in.
# MAGIC
# MAGIC `trigger(availableNow=True)` = process everything new, then stop. A scheduled job can then use streaming code like a batch.
# MAGIC
# MAGIC Local equivalent: `src/cartiq/pipeline/bronze.py` (all columns as strings, plus `_ingested_at` and `_source_file`).

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

from pyspark.sql import functions as F


def ingest_to_bronze(table_name: str):
    stream = (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "csv")
        .option("header", "true")
        .option("cloudFiles.inferColumnTypes", "false")  # Bronze keeps raw strings
        .option("cloudFiles.schemaLocation", f"{CHECKPOINTS}/{table_name}/schema")
        .load(f"{LANDING}{table_name}/")
        .withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_name"))
    )
    return (
        stream.writeStream.option("checkpointLocation", f"{CHECKPOINTS}/{table_name}/bronze")
        .trigger(availableNow=True)
        .toTable(uc("bronze", table_name))
    )


queries = [ingest_to_bronze(name) for name in SOURCE_TABLES]
for query in queries:
    query.awaitTermination()
