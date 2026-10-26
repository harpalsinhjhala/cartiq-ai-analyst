# Databricks notebook source
# MAGIC %md
# MAGIC # 04 · Data quality gate
# MAGIC Runs the same SQL checks as `src/cartiq/pipeline/dq.py` against the Unity Catalog tables and appends the results to `gold._dq_results`.
# MAGIC If any error-severity check fails, the notebook raises, the Workflow job fails, and downstream consumers keep the previous good data.

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

from datetime import datetime, timezone

from cartiq.pipeline.dq import all_checks

# The checks use short table names: expose the UC tables as temp views with those names.
for name in GOLD_TABLES:
    spark.table(uc("gold", name)).createOrReplaceTempView(name)
for name in SOURCE_TABLES:
    spark.table(uc("silver", name)).createOrReplaceTempView(f"silver_{name}")
    spark.table(uc("bronze", name)).createOrReplaceTempView(f"bronze_{name}")
spark.table(uc("silver", "_rejects")).createOrReplaceTempView("rejects")

run_at = datetime.now(timezone.utc).replace(tzinfo=None)
rows, failures = [], []
for check in all_checks():
    failing = spark.sql(check.failing_sql).first()[0] or 0
    total = spark.sql(check.total_sql).first()[0] or 0
    status = "PASS" if failing == 0 else ("FAIL" if check.severity == "error" else "WARN")
    rows.append((run_at, check.name, check.category, check.severity, status, failing, total))
    if status == "FAIL":
        failures.append(check.name)

schema = (
    "run_at timestamp, check_name string, category string, severity string, "
    "status string, failing_rows long, total_rows long"
)
results = spark.createDataFrame(rows, schema)
results.write.mode("append").saveAsTable(uc("gold", "_dq_results"))
display(results.orderBy("status"))

if failures:
    raise Exception(f"Data quality gate failed: {failures}")
