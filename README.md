# CartIQ: AI Analytics Assistant for Quick Commerce

Ask business questions in plain English and get the answer, a chart, the SQL behind it, and a short insight.

> Work in progress. Built in phases; see [PROJECT_BRIEF.md](PROJECT_BRIEF.md).

| Phase | Scope | Status |
|---|---|---|
| 0 | Data profiling, repo scaffold, plan | ✅ |
| 1 | Bronze/Silver/Gold pipeline (PySpark + Delta), DQ checks, incremental load | ⏳ |
| 2 | Semantic layer + basic text-to-SQL | |
| 3 | LangGraph agent | |
| 4 | RAG, guardrails, observability | |
| 5 | Evaluation suite | |
| 6 | FastAPI + Streamlit | |
| 7 | MCP server | |
| 8 | Tests, CI, Docker | |
| 9 | Docs polish | |

## Quick start (so far)

Requires Python 3.10+ and Java 17 (for PySpark, from Phase 1).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m cartiq.profiling.profile_data
```

Data findings: [docs/DATA_PROFILE.md](docs/DATA_PROFILE.md).
