# Running CartIQ's pipeline on Azure Databricks

These notebooks have **not been executed**. They show how the local pipeline maps onto Azure Databricks + ADLS Gen2, and they reuse the same `cartiq` Python package for every transformation. Only the I/O layer changes.

## Local vs Databricks

| Concern | Local (this repo) | Azure Databricks |
|---|---|---|
| Storage | `data/lake/{bronze,silver,gold}` folders | ADLS Gen2 containers `landing`, plus Unity Catalog schemas `cartiq.bronze / silver / gold` |
| Spark session | `cartiq.pipeline.spark.get_spark()` (local mode, Delta jars via pip) | Provided by the cluster; Delta built in |
| Raw ingest | `bronze.py` reads a CSV path | **Auto Loader** (`cloudFiles`) with a checkpoint; picks up only new files |
| Incremental Silver | `run.py --incremental <file>` | **Change Data Feed** on Bronze + a `_watermarks` control table |
| Upserts | `DeltaTable.merge` | Same API, on UC tables (`DeltaTable.forName`) |
| Gold | full rebuild or targeted `replaceWhere` | Full rebuild (shown), `OPTIMIZE … ZORDER BY` |
| DQ gate | `dq.py`, raises `DataQualityError` | `04_data_quality`, raises → job task fails |
| Orchestration | one Python command | **Databricks Workflows** job (below) |
| Secrets | `.env` | Key Vault–backed secret scope, or a UC storage credential (managed identity) |
| Serving to the agent | DuckDB over Delta files | Databricks SQL Warehouse (serverless), or keep DuckDB reading the ADLS Delta files |

## Setup (one-time)

1. **Storage:** create an ADLS Gen2 account (hierarchical namespace on) with a `landing` container. Raw CSVs go in `landing/<table_name>/`.
2. **Unity Catalog:** create a storage credential (Access Connector for Azure Databricks, i.e. a managed identity with *Storage Blob Data Contributor*) and an external location for the container. Then create the catalog: `CREATE CATALOG cartiq;`
3. **Package:** build the wheel with `python -m pip wheel . -w dist --no-deps` and upload `dist/cartiq-*.whl` to a UC volume. Add it as a cluster or job library.
4. **Notebooks:** import `databricks/notebooks/*.py`. The `# Databricks notebook source` header makes Databricks open them as notebooks.

## Workflows job

```
cartiq_daily (schedule: 02:00 IST)
├── bronze   → 01_bronze_autoloader
├── silver   → 02_silver          (depends on bronze)
├── gold     → 03_gold            (depends on silver)
└── dq_gate  → 04_data_quality    (depends on gold; failure alerts by email)
```

- **Compute:** a single-node job cluster (e.g. `Standard_D4ds_v5`, latest LTS runtime) is plenty for this data. Job clusters terminate when the run ends, so you only pay while it runs.
- **Parameters:** `mode=incremental` daily, `mode=full` for backfills.
- **Deployment:** define the job in a **Databricks Asset Bundle** (`databricks.yml`) so it is versioned in git and deployed from CI with `databricks bundle deploy -t prod`.

## Cost notes

With about 5,000 orders over 20 months, the whole pipeline needs a few minutes of single-node compute a day, which comes to a few dollars a month. Spark is here for **parity with production patterns** (Auto Loader, MERGE, CDF, UC), not because the data needs it. See `docs/DECISIONS.md`.
