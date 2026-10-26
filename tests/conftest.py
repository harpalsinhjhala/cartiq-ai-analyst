"""Shared pytest fixtures."""

from __future__ import annotations

from datetime import datetime

import pytest


@pytest.fixture(scope="session")
def spark():
    """One local SparkSession for the whole test run (startup takes ~15s)."""
    from cartiq.pipeline.spark import get_spark

    session = get_spark("cartiq-tests")
    yield session
    session.stop()


@pytest.fixture
def bronze_frame(spark):
    """Build a Bronze-shaped DataFrame: all-string columns plus load metadata."""

    def make(rows: list[dict], source_file: str = "test.csv", ingested_at: str = "2024-01-01"):
        columns = list(rows[0])
        data = [[None if r[c] is None else str(r[c]) for c in columns] for r in rows]
        schema = ", ".join(f"`{c}` string" for c in columns)
        df = spark.createDataFrame(data, schema)
        from pyspark.sql import functions as F

        return df.withColumn(
            "_ingested_at", F.lit(datetime.fromisoformat(ingested_at)).cast("timestamp")
        ).withColumn("_source_file", F.lit(source_file))

    return make
