# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Config
# MAGIC Shared settings for the CartIQ pipeline on Azure Databricks. Run via `%run ./00_config` from the other notebooks.
# MAGIC
# MAGIC Local equivalent: `src/cartiq/config.py` + `src/cartiq/pipeline/spark.py`. On Databricks the Spark session and Delta already exist, so there is no session setup here.

# COMMAND ----------

dbutils.widgets.text("storage_account", "cartiqlake", "ADLS Gen2 account")
dbutils.widgets.text("catalog", "cartiq", "Unity Catalog catalog")
dbutils.widgets.dropdown("mode", "incremental", ["full", "incremental"], "Run mode")

STORAGE_ACCOUNT = dbutils.widgets.get("storage_account")
CATALOG = dbutils.widgets.get("catalog")
MODE = dbutils.widgets.get("mode")


def abfss(container: str, path: str = "") -> str:
    """ADLS Gen2 URI. Raw files land in the `landing` container under <table>/."""
    return f"abfss://{container}@{STORAGE_ACCOUNT}.dfs.core.windows.net/{path}"


LANDING = abfss("landing")
CHECKPOINTS = abfss("landing", "_checkpoints")


def uc(layer: str, table: str) -> str:
    """Unity Catalog name. Schemas mirror the layers: cartiq.bronze.fact_orders, ..."""
    return f"{CATALOG}.{layer}.{table}"


# COMMAND ----------

# MAGIC %md
# MAGIC ## Storage access
# MAGIC With Unity Catalog, access to ADLS is granted through an **external location** + **storage credential** (a managed identity), so no keys appear in code.
# MAGIC The commented block shows the older service-principal pattern, with the secret read from a Key Vault–backed secret scope.

# COMMAND ----------

# acct = f"{STORAGE_ACCOUNT}.dfs.core.windows.net"
# spark.conf.set(f"fs.azure.account.auth.type.{acct}", "OAuth")
# spark.conf.set(f"fs.azure.account.oauth.provider.type.{acct}",
#                "org.apache.hadoop.fs.azurebfs.oauth2.ClientCredsTokenProvider")
# spark.conf.set(f"fs.azure.account.oauth2.client.id.{acct}",
#                dbutils.secrets.get("cartiq-kv", "sp-client-id"))
# spark.conf.set(f"fs.azure.account.oauth2.client.secret.{acct}",
#                dbutils.secrets.get("cartiq-kv", "sp-client-secret"))
# tenant = dbutils.secrets.get("cartiq-kv", "tenant-id")
# spark.conf.set(f"fs.azure.account.oauth2.client.endpoint.{acct}",
#                f"https://login.microsoftonline.com/{tenant}/oauth2/token")

# COMMAND ----------

# The cartiq package is installed on the cluster as a wheel built from this repo,
# so the notebooks reuse exactly the transformation code that runs locally.
from cartiq.pipeline.tables import GOLD_TABLES, SOURCE_TABLES  # noqa: E402, F401

for layer in ("bronze", "silver", "gold"):
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{layer}")
