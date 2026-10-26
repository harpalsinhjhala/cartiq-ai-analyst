# Windows equivalent of the Makefile.  Usage:  .\tasks.ps1 <task>
# Tasks are added phase by phase.
param([Parameter(Mandatory = $true)][string]$Task)

$py = ".venv\Scripts\python.exe"

switch ($Task) {
    "setup"   { python -m venv .venv; & $py -m pip install -e ".[dev]" }
    "profile" { & $py -m cartiq.profiling.profile_data }
    "lint"    { & $py -m ruff check src tests; & $py -m ruff format --check src tests }
    "test"    { & $py -m pytest }
    default   { Write-Error "Unknown task '$Task'. Available: setup, profile, lint, test" }
}
