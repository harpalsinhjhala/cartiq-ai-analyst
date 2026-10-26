# Architecture Decision Records

Short records of the significant choices, why they were made, and what they cost. Newest at the bottom.

---

## ADR-001: PySpark + Delta Lake for the pipeline, even though the data is small
**Context:** About 90k rows in total. pandas or DuckDB could transform this in under a second.
**Decision:** Use PySpark (local mode) with Delta Lake.
**Why:** The project targets Data Engineering roles where Databricks is the standard platform. Running the same code locally that would run on Databricks shows production patterns that pandas can't: MERGE/upsert, ACID table versions, `replaceWhere`, Delta history and schema enforcement.
**Cost:** Slower. A full run takes about 3 minutes, mostly Spark startup and many small DQ queries. Spark on Windows also needs Java 17 plus `winutils.exe`/`hadoop.dll`, which are stored project-locally in `.tools/hadoop` (gitignored). The documented fallback, if Spark becomes a blocker, is DuckDB.

## ADR-002: DuckDB as the serving layer
**Context:** The agent needs to run many small SQL queries with low latency. A Spark session takes about 15s to start and uses roughly 1 GB of RAM.
**Decision:** The agent queries Gold through DuckDB views over `delta_scan(...)`.
**Why:** It starts in milliseconds and reads Delta natively, so there is no copy and no stale data. `delta_scan` can't write back, so the Gold data can't be changed from this layer. The SQL dialect is close to Spark SQL and standard SQL.
**Cost:** It's a single-process engine. The cloud equivalent is a Databricks SQL Warehouse.

## ADR-003: Bronze stores every column as a string
**Decision:** `inferSchema=false`. Typing happens in Silver with `try_cast`.
**Why:** Bronze must be an exact copy of what arrived. If a source sends `"31/02/2024"`, Bronze keeps it and Silver rejects the row with the reason `unparseable registration_date`. Type inference would silently turn it into NULL, or fail the whole load.

## ADR-004: Reject hard failures; flag known source issues
**Decision:** Rows go to `silver/_rejects` (with the reason and the raw JSON) only when they can't be trusted at all: missing or unparseable key fields, orphan foreign keys, negative amounts, impossible values. Known, explainable issues are kept and flagged (`damage_exceeds_received`, `registered_after_first_order`, `pincode_valid`), and DQ reports them as WARN.
**Why:** Rejecting the 39% of inventory rows where damage exceeds receipts would destroy the inventory analysis for no gain. Flags keep the data usable and the issue visible.

## ADR-005: ROAS is always computed from sums; the source ROAS column is hidden
**Context:** The source `roas` column has zero correlation with `revenue_generated / spend` (DATA_PROFILE §3.2).
**Decision:** Silver keeps it as `roas_reported`. Gold doesn't expose it. The metric is `SUM(revenue_generated) / SUM(spend)`.
**Why:** If the agent can't see the column, it can't pick the wrong one.

## ADR-006: Aggregate tables hold only additive measures
**Decision:** The `agg_*` tables store sums and counts, never ratios.
**Why:** Averaging pre-computed ratios gives wrong results at a coarser grain (the average of daily ROAS ≠ monthly ROAS). Storing numerators and denominators keeps every ratio correct at any grain. The same principle as `DIVIDE(SUM(), SUM())` in DAX.

## ADR-007: Natural keys, Type 1 dimensions
**Decision:** Use the source IDs as keys. Dimensions are overwritten on change.
**Why:** The IDs are unique and stable, and nothing requires point-in-time history yet. If segment history matters later, `dim_customer` becomes SCD Type 2 with a surrogate key.

## ADR-008: No table partitioning
**Decision:** Gold tables aren't partitioned.
**Why:** At 5k–75k rows, partitioning by date would create hundreds of tiny files and make every query slower. Delta's guidance is to partition only once partitions exceed about 1 GB. On Databricks the notebook runs `OPTIMIZE … ZORDER BY (order_date)` instead.

## ADR-009: Incremental = MERGE facts + targeted recompute of aggregates
**Decision:** New files are appended to Bronze and MERGEd into Silver and Gold facts on the primary key. Aggregates are recomputed only for the dates and months the batch touches, and swapped in atomically with `replaceWhere`. `fact_orders` recomputes the full history of affected customers so `customer_order_seq` stays correct.
**Why:** It's correct for corrections as well as inserts, idempotent (re-running the same file changes nothing), and avoids a full reload.
**Cost:** Dimension-derived attributes from the source (`dim_customer.first_order_date`) aren't recomputed (see DATA_MODEL "Known limitation").

## ADR-010: Pure transformation functions, environment-specific I/O
**Decision:** `to_silver()` and every `build_*()` in `gold.py` take DataFrames and return DataFrames, without reading or writing files. `run.py` (local) and the `databricks/` notebooks (cloud) each handle their own I/O.
**Why:** The same code runs on a laptop and on Databricks, and the transforms are unit-testable with tiny in-memory DataFrames.

## ADR-011: DQ checks are written as SQL
**Decision:** Each check is a `SELECT COUNT(*)` of failing rows, with severity `error` (fails the run) or `warn` (reported only).
**Why:** Anyone who knows SQL can read, review and add checks. The same checks run locally and in the Databricks notebook. Results are appended to a Delta table, so trends across runs can be queried.
