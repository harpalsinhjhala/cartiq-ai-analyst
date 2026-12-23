# Architecture

## Overview

```mermaid
flowchart TB
    subgraph pipeline [Data pipeline: PySpark + Delta]
        raw[CSV files] --> bronze[Bronze] --> silver[Silver] --> gold[Gold star schema]
        gold --> dq{63 DQ checks}
    end
    dq --> duck[(DuckDB<br/>in memory, locked)]
    sem[semantic/*.yaml] --> tools
    glossary[Business glossary] --> chroma[(ChromaDB)] --> tools
    sem --> chroma
    duck --> tools[Tools + guardrails]
    tools --> agent[LangGraph agent] --> api[FastAPI] --> ui[Streamlit]
    tools --> mcp[MCP server] --> claude[Claude Desktop]
    agent <--> llm[LLM: Groq, Anthropic,<br/>OpenAI or Azure OpenAI]
    agent --> log[(SQLite request log)]
```

## The agent

```mermaid
stateDiagram-v2
    [*] --> guard
    guard --> [*]: refused
    guard --> retrieve
    retrieve --> plan
    plan --> [*]: definition or out of scope
    plan --> run_step: data question
    run_step --> fix_sql: error
    fix_sql --> run_step: at most 3 attempts
    run_step --> run_step: next step
    run_step --> chart: all steps done
    chart --> insight
    insight --> [*]
```

| Node | LLM? | Job |
|---|---|---|
| guard | no | Refuse clear attempts to change data or override instructions |
| retrieve | no | Find relevant metrics, tables and glossary sections |
| plan | yes | Resolve the follow-up, choose the route, write 1-3 SQL steps |
| run_step | no | Validate and run one query |
| fix_sql | yes | Correct the query using the error message |
| chart | no | Choose and draw the chart by rule |
| insight | yes | Write 2-3 sentences; every number is checked against the result |

## Guardrails, in order

1. **Question guard:** patterns for destructive and injection requests. Cheap and easy to get around, so nothing depends on it.
2. **SQL validator** (sqlglot): parses the query, allows one SELECT on listed tables, traces customer-level columns through CTEs and aliases, enforces a LIMIT.
3. **Locked database:** in-memory copy, no file access, configuration locked, query timeout.
4. **Number check** on the written answer.

## Code map

| Folder | Contents |
|---|---|
| `src/cartiq/pipeline` | Bronze, Silver, Gold, DQ, incremental load |
| `src/cartiq/serving` | DuckDB store, snapshot export |
| `src/cartiq/semantic` | Loads the YAML files, relative dates |
| `src/cartiq/rag` | ChromaDB index |
| `src/cartiq/guardrails` | Question guard, SQL validator |
| `src/cartiq/tools` | Toolbox shared by agent and MCP server, charts |
| `src/cartiq/llm` | One interface over four providers |
| `src/cartiq/agent` | Graph, prompts, memory, number check, `CartIQ.ask()` |
| `src/cartiq/observability` | Request log and feedback |
| `src/cartiq/evaluation` | Golden question runner and scoring |
| `src/cartiq/api`, `ui`, `mcp_server` | The three ways in |

## Not built for production yet

- Conversation memory lives in the API process: it is lost on restart and not shared between replicas.
- The API has no authentication or per-user limit.
- The request log is a local SQLite file.
