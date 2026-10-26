# Windows equivalent of the Makefile.  Usage:  .\tasks.ps1 <task>
# Tasks are added phase by phase.
param([Parameter(Mandatory = $true)][string]$Task)

$py = ".venv\Scripts\python.exe"

switch ($Task) {
    "setup"    { python -m venv .venv; & $py -m pip install -e ".[dev]" }
    "profile"  { & $py -m cartiq.profiling.profile_data }
    "pipeline" { & $py -m cartiq.pipeline.run }
    "demo"     { & $py -m cartiq.pipeline.incremental_demo }
    "serve"    { & $py -m cartiq.serving.duckdb_store }
    "lint"     { & $py -m ruff check src tests databricks; & $py -m ruff format --check src tests databricks }
    "test"     { & $py -m pytest }
    "test-fast" { & $py -m pytest -m "not spark" }
    default    { Write-Error "Unknown task '$Task'. Available: setup, profile, pipeline, demo, serve, lint, test, test-fast" }
}
