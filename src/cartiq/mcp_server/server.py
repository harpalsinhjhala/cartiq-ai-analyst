"""MCP server: lets Claude Desktop (or any MCP client) query the same data.

It offers the same tools as the agent, behind the same guardrails. It needs no LLM
key, because the client brings its own model.

    python -m cartiq.mcp_server.server        (stdio, started by the client)
"""

from __future__ import annotations

import json

import duckdb
from mcp.server.fastmcp import FastMCP

from cartiq.guardrails.sql_validator import SQLValidationError
from cartiq.semantic.model import load_semantic_model, resolve_rules
from cartiq.serving.duckdb_store import QueryTimeoutError, connect
from cartiq.tools.toolbox import run_checked_sql

MAX_ROWS = 200

model = load_semantic_model()
con = connect()
rules = resolve_rules(model, con)

server = FastMCP(
    "cartiq",
    instructions=(
        f"Read-only analytics data: {model.domain['name']}. Call list_tables first, and "
        "get_metric before calculating a KPI. Business rules:\n- " + "\n- ".join(rules)
    ),
)


@server.tool()
def list_tables() -> str:
    """List the available tables with their description and grain."""
    return "\n".join(f"{t.name}: {t.description} ({t.grain})" for t in model.tables.values())


@server.tool()
def describe_table(table: str) -> str:
    """Show columns, allowed values and join paths of one table."""
    if table not in model.tables:
        return f"Unknown table '{table}'. Available: {', '.join(model.tables)}."
    return model.tables[table].to_prompt()


@server.tool()
def get_metric(name: str) -> str:
    """Get the official definition and SQL of a metric, e.g. "ROAS" or "average order value"."""
    ids, _ = model.match_synonyms(name)
    if name.lower() in model.metrics:
        ids = [name.lower()]
    if not ids:
        known = ", ".join(m.name for m in model.metrics.values())
        return f"Unknown metric '{name}'. Available: {known}."
    return "\n".join(model.metrics[i].to_prompt() for i in ids)


@server.tool()
def run_readonly_sql(sql: str) -> str:
    """Run one DuckDB SELECT on the tables. At most 200 rows are returned, as JSON."""
    try:
        result = run_checked_sql(con, model, sql)
    except (SQLValidationError, QueryTimeoutError, duckdb.Error) as exc:
        return f"Error: {exc}"
    rows = json.loads(result.data.head(MAX_ROWS).to_json(orient="records", date_format="iso"))
    return json.dumps({"row_count": len(result.data), "rows": rows}, ensure_ascii=False)


if __name__ == "__main__":
    server.run()
