# Linux/macOS/CI task runner. On Windows use .\tasks.ps1 <task>.
PY := .venv/bin/python

.PHONY: setup setup-pipeline profile pipeline snapshot demo serve lint test test-fast eval eval-mock api ui up

setup:            # app, tests and tools
	python3 -m venv .venv
	$(PY) -m pip install -e ".[dev]"

setup-pipeline:   # adds PySpark + Delta, only needed to rebuild the tables
	$(PY) -m pip install -e ".[dev,pipeline]"

profile:
	$(PY) -m cartiq.profiling.profile_data

pipeline:
	$(PY) -m cartiq.pipeline.run

snapshot:         # refresh data/gold_snapshot from the lake
	$(PY) -m cartiq.serving.export_snapshot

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

eval:             # real LLM, about 25 minutes on Groq's free tier
	$(PY) -m cartiq.evaluation.run

eval-mock:
	$(PY) -m cartiq.evaluation.run --mock

api:
	$(PY) -m uvicorn cartiq.api.main:app --port 8000

ui:
	$(PY) -m streamlit run src/cartiq/ui/app.py

up:
	docker compose up --build
