# Windows equivalent of the Makefile.  Usage:  .\tasks.ps1 <task>
param([Parameter(Mandatory = $true)][string]$Task)

$py = ".venv\Scripts\python.exe"
$env:PYTHONUTF8 = "1"

switch ($Task) {
    "setup"          { python -m venv .venv; & $py -m pip install -e ".[dev]" }
    "setup-pipeline" { & $py -m pip install -e ".[dev,pipeline]" }
    "profile"        { & $py -m cartiq.profiling.profile_data }
    "pipeline"       { & $py -m cartiq.pipeline.run }
    "snapshot"       { & $py -m cartiq.serving.export_snapshot }
    "demo"           { & $py -m cartiq.pipeline.incremental_demo }
    "serve"          { & $py -m cartiq.serving.duckdb_store }
    "lint"           { & $py -m ruff check src tests databricks; & $py -m ruff format --check src tests databricks }
    "test"           { & $py -m pytest }
    "test-fast"      { & $py -m pytest -m "not spark" }
    "eval"           { & $py -m cartiq.evaluation.run }
    "eval-mock"      { & $py -m cartiq.evaluation.run --mock }
    "api"            { & $py -m uvicorn cartiq.api.main:app --port 8000 }
    "ui"             { & $py -m streamlit run src/cartiq/ui/app.py }
    "up"             { docker compose up --build }
    default          { Write-Error "Unknown task '$Task'. Available: setup, setup-pipeline, profile, pipeline, snapshot, demo, serve, lint, test, test-fast, eval, eval-mock, api, ui, up" }
}
