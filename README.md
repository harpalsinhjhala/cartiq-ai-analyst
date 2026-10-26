# CartIQ: AI Analytics Assistant for Quick Commerce

Ask business questions in plain English and get the answer, a chart, the SQL behind it, and a short insight.

> Work in progress, built in phases. See [PROJECT_BRIEF.md](PROJECT_BRIEF.md).

| Phase | Scope | Status |
|---|---|---|
| 0 | Data profiling, repo scaffold, plan | ✅ |
| 1 | Bronze/Silver/Gold pipeline (PySpark + Delta), DQ checks, incremental load, DuckDB serving | ✅ |
| 2 | Semantic layer + basic text-to-SQL | ⏳ |
| 3 | LangGraph agent | |
| 4 | RAG, guardrails, observability | |
| 5 | Evaluation suite | |
| 6 | FastAPI + Streamlit | |
| 7 | MCP server | |
| 8 | Tests, CI, Docker | |
| 9 | Docs polish | |

## Data pipeline

```mermaid
flowchart LR
    raw[CSV files] --> bronze[Bronze<br/>raw + metadata]
    bronze --> silver[Silver<br/>typed, cleaned]
    bronze --> rejects[Rejects<br/>with reason]
    silver --> gold[Gold<br/>star schema]
    gold --> dq{63 DQ checks}
    dq --> duckdb[DuckDB<br/>read-only serving]
```

- **Medallion architecture** in PySpark + Delta Lake, mirroring Azure Databricks ([databricks/](databricks/)).
- **Incremental loads** via Delta MERGE and targeted `replaceWhere`. Proof from a real run: [docs/dq/INCREMENTAL_DEMO.md](docs/dq/INCREMENTAL_DEMO.md).
- **Data quality gate:** primary keys, foreign keys, ranges, cross-field consistency and reconciliation, written as SQL. Latest run: [docs/dq/DQ_REPORT.md](docs/dq/DQ_REPORT.md).
- **Model:** [docs/DATA_MODEL.md](docs/DATA_MODEL.md) · Data findings: [docs/DATA_PROFILE.md](docs/DATA_PROFILE.md) · Design choices: [docs/DECISIONS.md](docs/DECISIONS.md)

## Quick start

Requires Python 3.10+ and Java 17.

```powershell
.\tasks.ps1 setup       # venv + dependencies
.\tasks.ps1 pipeline    # Bronze -> Silver -> Gold -> DQ  (~3 min)
.\tasks.ps1 serve       # row counts of every Gold table via DuckDB
.\tasks.ps1 demo        # incremental MERGE demo in a separate lake folder
```

On Linux/macOS use `make <target>`.

### Windows setup for Spark
Spark on Windows needs `winutils.exe` and `hadoop.dll` (Hadoop 3.3.x builds, from `github.com/cdarlint/winutils`) in `.tools/hadoop/bin/`. The pipeline sets `HADOOP_HOME` to that folder automatically, with no system-wide changes. Linux, macOS and Databricks don't need this.

You may see a harmless `'+' is not recognized` line at Spark startup. Spark's Windows launch scripts mis-parse the `+` in this folder's path, but the run is not affected.
