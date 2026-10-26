"""Serving layer: query Gold Delta tables with DuckDB.

Spark is great for building the tables but slow to start (~15s) for a chat app.
DuckDB starts instantly and reads the Delta tables directly through its `delta`
extension, so the agent gets fast SQL without a running Spark cluster.

Each Gold table becomes a DuckDB VIEW over `delta_scan(...)`. Views always see the
latest Delta version, and DuckDB cannot write back through delta_scan, so the Gold
data itself is read-only from here. (SQL-level guardrails come in Phase 4.)
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from cartiq.config import LAKE, LakePaths
from cartiq.pipeline.tables import GOLD_TABLES


def connect(lake: LakePaths = LAKE) -> duckdb.DuckDBPyConnection:
    """Open an in-memory DuckDB connection with one view per Gold table."""
    con = duckdb.connect(database=":memory:")
    con.execute("INSTALL delta; LOAD delta;")
    for name in GOLD_TABLES:
        path = lake.table("gold", name)
        if not path.exists():
            raise FileNotFoundError(f"Gold table missing: {path}. Run the pipeline first.")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM delta_scan('{_sql_path(path)}')")
    return con


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def list_tables(con: duckdb.DuckDBPyConnection) -> list[str]:
    return [row[0] for row in con.execute("SHOW TABLES").fetchall()]


def main() -> None:
    """Quick check: row count of every Gold table via DuckDB."""
    con = connect()
    for name in list_tables(con):
        count = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        print(f"{name:<26} {count:>8,} rows")


if __name__ == "__main__":
    main()
