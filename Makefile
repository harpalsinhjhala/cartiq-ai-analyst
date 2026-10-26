# Linux/macOS/CI task runner. On Windows use .\tasks.ps1 <task>.
# Targets are added phase by phase.
PY := .venv/bin/python

.PHONY: setup profile lint test

setup:
	python -m venv .venv
	$(PY) -m pip install -e ".[dev]"

profile:
	$(PY) -m cartiq.profiling.profile_data

lint:
	$(PY) -m ruff check src tests
	$(PY) -m ruff format --check src tests

test:
	$(PY) -m pytest
