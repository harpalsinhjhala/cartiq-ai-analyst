# Linux/macOS/CI task runner. On Windows use .\tasks.ps1 <task>.
# Targets are added phase by phase.
PY := .venv/bin/python

.PHONY: setup profile pipeline demo serve lint test test-fast

setup:
	python -m venv .venv
	$(PY) -m pip install -e ".[dev]"

profile:
	$(PY) -m cartiq.profiling.profile_data

pipeline:
	$(PY) -m cartiq.pipeline.run

demo:
	$(PY) -m cartiq.pipeline.incremental_demo

serve:
	$(PY) -m cartiq.serving.duckdb_store

lint:
	$(PY) -m ruff check src tests databricks
	$(PY) -m ruff format --check src tests databricks

test:
	$(PY) -m pytest

test-fast:
	$(PY) -m pytest -m "not spark"
