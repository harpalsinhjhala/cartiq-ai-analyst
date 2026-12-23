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

## ADR-012: The app runs from a committed Parquet snapshot, PySpark is optional
**Context:** The app only reads Gold, but the pipeline needs Java, Spark and, on Windows, winutils.
**Decision:** `make snapshot` exports Gold to `data/gold_snapshot` (440 KB, committed). The app uses the pipeline output if it exists, else the snapshot. PySpark is an optional dependency.
**Why:** Anyone can try the app in minutes, and Docker and CI stay small.
**Cost:** The snapshot must be refreshed by hand after a pipeline change.

## ADR-013: Query a locked in-memory copy, not the files
**Decision:** At startup the Gold tables are loaded into in-memory DuckDB. External access is then switched off and the configuration locked.
**Why:** Text-to-SQL runs SQL written by a model. The validator is the first barrier; this is the second. Even a query that got past the validator can't read a file or damage the data.
**Cost:** Everything must fit in memory. With large data this becomes a read-only warehouse role instead.

## ADR-014: One planning call instead of a chain of small ones
**Decision:** Resolving the follow-up, choosing the route and writing the SQL is one LLM call. A second call writes the insight.
**Why:** Separate calls for routing, rewriting and SQL would double latency and quota use, and each hand-over can lose information. The free tier allows about 8,000 tokens a minute.
**Cost:** One prompt does several jobs, so a prompt change can have side effects. The golden questions exist to catch that.

## ADR-015: Rules decide everything that doesn't need a language model
**Decision:** Input guard, SQL validation, chart choice, metric lookup by synonym and the number check are plain code.
**Why:** Code is testable, free and gives the same result every time.

## ADR-016: Check the numbers in the written insight
**Decision:** Each number in the text must be found in the query result, as a value, a column total or a difference between two rows. If not, the text is dropped and the result is stated by a template.
**Why:** A wrong number in a confident sentence is the worst failure for an analytics tool.
**Cost:** It checks numbers, not words. "Higher than all others" can still be wrong; see Limitations in the README.

## ADR-017: Small retrieval, exact matches first
**Decision:** Synonyms are matched as whole words first. Vector search adds metrics that are close in meaning. The schema of all six tables is always sent.
**Why:** With 23 metrics, exact matches are more reliable than similarity scores. Vector search covers wording nobody listed. An earlier version also trimmed the schema to the tables of the matched metrics. A held-out question failed because "units" matched *units sold* and the inventory table was left out. At six tables, trimming saves little; it would be needed again with hundreds.

## ADR-018: The aggregate tables are not offered to the agent
**Decision:** The semantic layer lists the six facts and dimensions, not the `agg_*` tables.
**Why:** Two ways to calculate GMV means two ways to get it wrong, and at 5,000 orders the speed gain is nil. They remain for BI tools and for the pipeline's reconciliation checks.
