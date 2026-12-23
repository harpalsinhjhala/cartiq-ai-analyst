"""Serving layer: a locked, read-only DuckDB copy of the Gold tables.

Spark builds the tables but takes ~15s to start, too slow for a chat app. DuckDB
starts in about a second. The Gold tables are loaded into memory once, then the
connection is locked: DuckDB can no longer read or write any file, install
extensions or change its own settings. Even if a bad query got past the SQL
validator, it could only touch this in-memory copy.

Source of the tables:
  * data/lake/gold      Delta tables written by the pipeline (used if present)
  * data/gold_snapshot  small Parquet export, committed to git, so the app, CI and
                        Docker run without Spark or Java
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from cartiq.config import LAKE, SNAPSHOT_DIR, SQL_TIMEOUT_SECONDS


class QueryTimeoutError(Exception):
    """The query ran longer than the allowed time and was cancelled."""


@dataclass(frozen=True)
class GoldSource:
    kind: str  # "delta" or "snapshot"
    tables: dict[str, Path]


def find_gold_source(gold_dir: Path = LAKE.gold, snapshot_dir: Path = SNAPSHOT_DIR) -> GoldSource:
    """Prefer the pipeline output; fall back to the committed snapshot."""
    delta = {p.name: p for p in sorted(gold_dir.glob("*")) if (p / "_delta_log").is_dir()}
    if delta:
        return GoldSource("delta", delta)
    snapshot = {p.stem: p for p in sorted(snapshot_dir.glob("*.parquet"))}
    if snapshot:
        return GoldSource("snapshot", snapshot)
    raise FileNotFoundError(f"No Gold tables in {gold_dir} or {snapshot_dir}. Run the pipeline.")


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def connect(source: GoldSource | None = None) -> duckdb.DuckDBPyConnection:
    """Load every Gold table into memory and lock the connection."""
    source = source or find_gold_source()
    con = duckdb.connect(database=":memory:")
    if source.kind == "delta":
        con.execute("INSTALL delta; LOAD delta;")
    reader = "delta_scan" if source.kind == "delta" else "read_parquet"
    for name, path in source.tables.items():
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM {reader}('{_sql_path(path)}')")
    con.execute("SET python_enable_replacements = false")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


def run_query(
    con: duckdb.DuckDBPyConnection, sql: str, timeout: float = SQL_TIMEOUT_SECONDS
) -> pd.DataFrame:
    """Run one query on its own cursor and cancel it if it exceeds `timeout` seconds."""
    cursor = con.cursor()
    timed_out = threading.Event()

    def cancel() -> None:
        timed_out.set()
        cursor.interrupt()

    timer = threading.Timer(timeout, cancel)
    timer.start()
    try:
        return cursor.execute(sql).df()
    except duckdb.InterruptException as exc:
        if timed_out.is_set():
            raise QueryTimeoutError(f"Query cancelled after {timeout:g} seconds.") from exc
        raise
    finally:
        timer.cancel()
        cursor.close()


def export_snapshot(target: Path = SNAPSHOT_DIR) -> None:
    """Write the Delta Gold tables as Parquet files, for use without Spark."""
    source = find_gold_source()
    if source.kind != "delta":
        raise RuntimeError("Run the pipeline first: there are no Delta tables to export.")
    target.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(database=":memory:")
    con.execute("INSTALL delta; LOAD delta;")
    for name, path in source.tables.items():
        out = target / f"{name}.parquet"
        con.execute(
            f"COPY (SELECT * FROM delta_scan('{_sql_path(path)}') ORDER BY ALL) "
            f"TO '{_sql_path(out)}' (FORMAT parquet, COMPRESSION zstd)"
        )
        print(f"  {out.name:<34} {out.stat().st_size / 1024:>7,.0f} KB")


def main() -> None:
    """Quick check: row count of every Gold table via DuckDB."""
    source = find_gold_source()
    con = connect(source)
    print(f"Source: {source.kind}")
    for name in source.tables:
        count = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        print(f"{name:<26} {count:>8,} rows")


if __name__ == "__main__":
    main()
