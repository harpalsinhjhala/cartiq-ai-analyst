"""Create a local SparkSession with Delta Lake enabled.

On Databricks the session already exists (`spark`) with Delta built in, so none of
this file is needed there. Locally we must:
  1. add the Delta jars (configure_spark_with_delta_pip downloads them once),
  2. on Windows, point HADOOP_HOME at winutils.exe / hadoop.dll in .tools/hadoop.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

from cartiq.config import PROJECT_ROOT

LOCAL_HADOOP_HOME = PROJECT_ROOT / ".tools" / "hadoop"
LOG4J_CONFIG = Path(__file__).parent / "conf" / "log4j2.properties"


def _prepare_windows_environment() -> None:
    """Make winutils available to Spark on Windows (no system-wide changes)."""
    if sys.platform != "win32":
        return
    if not os.getenv("HADOOP_HOME"):
        if not (LOCAL_HADOOP_HOME / "bin" / "winutils.exe").exists():
            raise RuntimeError(
                "Spark on Windows needs winutils.exe. Expected it at "
                f"{LOCAL_HADOOP_HOME / 'bin'} (see README, 'Windows setup')."
            )
        os.environ["HADOOP_HOME"] = str(LOCAL_HADOOP_HOME)
    hadoop_bin = str(Path(os.environ["HADOOP_HOME"]) / "bin")
    if hadoop_bin not in os.environ["PATH"]:
        os.environ["PATH"] = hadoop_bin + os.pathsep + os.environ["PATH"]
    # Use this venv's Python for Spark workers too.
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)


def get_spark(app_name: str = "cartiq") -> SparkSession:
    """Return a local SparkSession configured for Delta Lake."""
    _prepare_windows_environment()
    log4j_uri = LOG4J_CONFIG.resolve().as_uri()
    builder = (
        SparkSession.builder.master("local[*]")
        .appName(app_name)
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"
        )
        # Our tables are small: 200 shuffle partitions (the default) just creates tiny files.
        .config("spark.sql.shuffle.partitions", "4")
        .config("spark.ui.enabled", "false")
        .config("spark.ui.showConsoleProgress", "false")
        .config("spark.sql.session.timeZone", "UTC")
        # Bind to loopback: on laptops with VPN / virtual adapters Spark can pick
        # an unreachable interface and the executor never registers.
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.driver.bindAddress", "127.0.0.1")
        .config("spark.driver.memory", "2g")
        .config("spark.driver.extraJavaOptions", f"-Dlog4j.configurationFile={log4j_uri}")
    )
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark
