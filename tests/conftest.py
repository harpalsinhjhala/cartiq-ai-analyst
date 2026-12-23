"""Shared pytest fixtures."""

from __future__ import annotations

import importlib.util
from datetime import datetime

import pytest

if importlib.util.find_spec("pyspark") is None:
    # PySpark is optional; these files need it.
    collect_ignore = ["test_dq.py", "test_gold.py", "test_silver.py"]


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


# --- app tests: DuckDB on the committed Gold snapshot, no Spark and no API key ---


@pytest.fixture(scope="session")
def store():
    """The locked in-memory database, loaded from data/gold_snapshot."""
    from cartiq.config import PROJECT_ROOT
    from cartiq.serving.duckdb_store import GoldSource, connect

    folder = PROJECT_ROOT / "data" / "gold_snapshot"
    return connect(GoldSource("snapshot", {p.stem: p for p in sorted(folder.glob("*.parquet"))}))


@pytest.fixture(scope="session")
def toolbox(store):
    from cartiq.rag.index import build_index
    from cartiq.semantic.model import load_semantic_model
    from cartiq.tools.toolbox import Toolbox

    model = load_semantic_model()
    return Toolbox(store, model, build_index(model, embeddings="hash", persist_dir=None))


@pytest.fixture
def make_cartiq(toolbox, tmp_path):
    """Build a CartIQ whose LLM replays the given replies."""
    from cartiq.agent.service import CartIQ
    from cartiq.config import LLMSettings
    from cartiq.observability.request_log import RequestLog
    from tests.fakes import ScriptedLLM

    def make(llm):
        llm = ScriptedLLM(llm) if isinstance(llm, list) else llm
        settings = LLMSettings("groq", "scripted", "none")
        return CartIQ(toolbox, llm, RequestLog(tmp_path / "log.sqlite"), settings)

    return make
