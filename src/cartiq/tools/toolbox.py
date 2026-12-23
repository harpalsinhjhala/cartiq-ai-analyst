"""The tools shared by the agent and the MCP server.

get_schema             tables and columns, as prompt text
search_semantic_layer  metrics, filters and tables relevant to a question
search_docs            glossary sections relevant to a question
run_sql                validate, then run, a read-only query
make_chart             Plotly figure for a result
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import pandas as pd

from cartiq.guardrails.sql_validator import validate_sql
from cartiq.rag.index import Document, SearchIndex, build_index
from cartiq.semantic.model import Metric, SemanticModel, load_semantic_model, resolve_rules
from cartiq.serving.duckdb_store import connect, run_query
from cartiq.tools.charts import make_chart

MAX_METRICS = 8


@dataclass(frozen=True)
class SemanticContext:
    """The part of the semantic layer that matters for one question."""

    metrics: list[Metric]
    tables: list[str]
    filters: dict[str, str]


@dataclass(frozen=True)
class QueryResult:
    sql: str  # as executed, including the enforced LIMIT
    data: pd.DataFrame


def run_checked_sql(con: duckdb.DuckDBPyConnection, model: SemanticModel, sql: str) -> QueryResult:
    """The only way SQL reaches the database: validate, then run with a timeout."""
    checked = validate_sql(sql, model.schema(), model.sensitive_columns)
    return QueryResult(checked.sql, run_query(con, checked.sql))


class Toolbox:
    def __init__(
        self,
        con: duckdb.DuckDBPyConnection | None = None,
        model: SemanticModel | None = None,
        index: SearchIndex | None = None,
    ) -> None:
        self.model = model or load_semantic_model()
        self.con = con or connect()
        self.index = index or build_index(self.model)
        self.rules = resolve_rules(self.model, self.con)

    def get_schema(self, tables: list[str] | None = None) -> str:
        names = tables or list(self.model.tables)
        return "\n\n".join(self.model.tables[n].to_prompt() for n in names)

    def search_semantic_layer(self, question: str) -> SemanticContext:
        """Exact synonym matches first, then metrics that are close in meaning."""
        matched, filters = self.model.match_synonyms(question)
        similar = [
            d.id.removeprefix("metric:") for d in self.index.search(question, "metric", limit=4)
        ]
        ids = list(dict.fromkeys(matched + similar))[:MAX_METRICS]
        metrics = [self.model.metrics[i] for i in ids]
        if not matched:
            # Nothing certain to go on: show every table rather than guess wrong.
            return SemanticContext(metrics, list(self.model.tables), filters)
        needed = {t for i in matched for t in self.model.metrics[i].tables}
        needed |= {t for t in self.model.tables if any(f"{t}." in f for f in filters.values())}
        for table in list(needed):
            needed |= self.model.join_tables(table)
        return SemanticContext(metrics, [t for t in self.model.tables if t in needed], filters)

    def search_docs(self, question: str, limit: int = 3) -> list[Document]:
        return self.index.search(question, "glossary", limit)

    def run_sql(self, sql: str) -> QueryResult:
        return run_checked_sql(self.con, self.model, sql)

    def make_chart(self, df: pd.DataFrame, chart_type: str = "auto", title: str = ""):
        return make_chart(df, chart_type, title)
