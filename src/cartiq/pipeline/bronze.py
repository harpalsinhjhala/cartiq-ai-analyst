"""Bronze layer: land raw CSVs as Delta tables, unchanged, plus load metadata.

Every column is read as a string on purpose. Bronze must hold exactly what the
source sent; typing (and rejecting values that do not parse) is Silver's job.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from cartiq.config import LakePaths
from cartiq.pipeline.delta_io import append_delta, overwrite_delta
from cartiq.pipeline.tables import SourceTable


def read_raw_csv(spark: SparkSession, csv_path: Path) -> DataFrame:
    """Read a CSV with all columns as strings and add ingestion metadata."""
    df = (
        spark.read.option("header", "true")
        .option("inferSchema", "false")
        .option("encoding", "UTF-8")
        .csv(csv_path.as_posix())
    )
    # A fixed literal (not current_timestamp()) so every re-read of this
    # DataFrame carries the same load time.
    ingested_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return df.withColumn("_ingested_at", F.lit(ingested_at).cast("timestamp")).withColumn(
        "_source_file", F.lit(csv_path.name)
    )


def load_bronze(
    spark: SparkSession, table: SourceTable, csv_path: Path, lake: LakePaths, mode: str
) -> DataFrame:
    """Write one CSV to its Bronze table and return the newly landed rows.

    full        -> overwrite the Bronze table (fresh rebuild from data/raw)
    incremental -> append; Bronze keeps every file ever received (an audit trail)
    """
    df = read_raw_csv(spark, csv_path)
    target = lake.table("bronze", table.name)
    if mode == "full":
        overwrite_delta(df, target)
    else:
        append_delta(df, target)
    return df
