"""python -m cartiq.serving.export_snapshot: refresh data/gold_snapshot from the lake."""

from cartiq.serving.duckdb_store import export_snapshot

if __name__ == "__main__":
    export_snapshot()
