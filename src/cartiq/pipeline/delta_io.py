"""Small helpers for reading and writing Delta tables.

Two write modes are used across the pipeline:
  * "overwrite": full rebuild of the table (first load, or `--full-refresh`).
  * "merge": upsert on key columns, i.e. update rows whose key exists, insert the rest.
    This is what makes incremental loads possible without reloading everything.
"""

from __future__ import annotations

from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import DataFrame, SparkSession


def table_exists(spark: SparkSession, path: Path) -> bool:
    return DeltaTable.isDeltaTable(spark, path.as_posix())


def read_delta(spark: SparkSession, path: Path) -> DataFrame:
    return spark.read.format("delta").load(path.as_posix())


def overwrite_delta(df: DataFrame, path: Path) -> None:
    """Replace the table contents (and schema) with `df`."""
    (
        df.write.format("delta")
        .mode("overwrite")
        .option("overwriteSchema", "true")
        .save(path.as_posix())
    )


def append_delta(df: DataFrame, path: Path) -> None:
    df.write.format("delta").mode("append").save(path.as_posix())


def merge_delta(spark: SparkSession, df: DataFrame, path: Path, keys: tuple[str, ...]) -> None:
    """Upsert `df` into the Delta table at `path`, matching on `keys`.

    Equivalent SQL:
        MERGE INTO target t USING source s ON t.k1 = s.k1 AND ...
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
    """
    if not table_exists(spark, path):
        overwrite_delta(df, path)
        return
    condition = " AND ".join(f"t.`{k}` = s.`{k}`" for k in keys)
    (
        DeltaTable.forPath(spark, path.as_posix())
        .alias("t")
        .merge(df.alias("s"), condition)
        .whenMatchedUpdateAll()
        .whenNotMatchedInsertAll()
        .execute()
    )


def write_delta(
    spark: SparkSession, df: DataFrame, path: Path, mode: str, keys: tuple[str, ...]
) -> None:
    """Dispatch to overwrite or merge based on the pipeline run mode."""
    if mode == "full":
        overwrite_delta(df, path)
    elif mode == "incremental":
        merge_delta(spark, df, path, keys)
    else:
        raise ValueError(f"Unknown write mode: {mode!r}")
