"""Load the semantic layer (semantic/*.yaml) and turn it into prompt text.

The semantic layer is the only place that knows about the business. The agent,
the guardrails and the UI read it through this module, which is what makes them
reusable for another domain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import duckdb
import yaml

from cartiq.config import SEMANTIC_DIR


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str
    values: tuple[str, ...] = ()
    sensitive: bool = False
    hidden: bool = False
    sort_key_for: str | None = None

    def to_prompt(self) -> str:
        text = f"  {self.name} {self.type}: {self.description}"
        if self.values:
            text += " | values: " + ", ".join(f"'{v}'" for v in self.values)
        if self.sort_key_for:
            text += " | ORDER BY only"
        return text


@dataclass(frozen=True)
class Table:
    name: str
    description: str
    grain: str
    columns: tuple[Column, ...]
    joins: tuple[str, ...] = ()
    date_column: str | None = None

    def to_prompt(self) -> str:
        lines = [f"TABLE {self.name}: {self.description} Grain: {self.grain}."]
        lines += [c.to_prompt() for c in self.columns if not c.hidden]
        lines += [f"  JOIN {j}" for j in self.joins]
        return "\n".join(lines)


@dataclass(frozen=True)
class Metric:
    id: str
    name: str
    description: str
    sql: str
    tables: tuple[str, ...]
    unit: str
    synonyms: tuple[str, ...] = ()

    def to_prompt(self) -> str:
        return f"- {self.name}: {self.description} SQL: {self.sql}"


@dataclass(frozen=True)
class SemanticModel:
    domain: dict
    tables: dict[str, Table]
    metrics: dict[str, Metric]
    filters: dict[str, str]
    rules: tuple[str, ...]
    as_of: dict

    @property
    def sensitive_columns(self) -> set[str]:
        return {c.name for t in self.tables.values() for c in t.columns if c.sensitive}

    def schema(self) -> dict[str, dict[str, str]]:
        """{table: {column: type}} in the shape sqlglot expects."""
        return {t.name: {c.name: c.type for c in t.columns} for t in self.tables.values()}

    def join_tables(self, table: str) -> set[str]:
        """Tables that `table` can join to."""
        found = set()
        for join in self.tables[table].joins:
            found |= {side.strip().split(".")[0] for side in join.split("=")}
        return found - {table}

    def match_synonyms(self, question: str) -> tuple[list[str], dict[str, str]]:
        """Metric ids and filters whose synonyms appear in the question as whole words."""
        metric_ids = [m.id for m in self.metrics.values() if _mentions(question, m.synonyms)]
        filters = {p: sql for p, sql in self.filters.items() if _mentions(question, (p,))}
        return metric_ids, filters


def _mentions(question: str, phrases: tuple[str, ...]) -> bool:
    text = question.lower()
    return any(re.search(rf"(?<!\w){re.escape(p.lower())}(?!\w)", text) for p in phrases)


def _read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_semantic_model(folder: Path = SEMANTIC_DIR) -> SemanticModel:
    """Read the four YAML files into typed objects."""
    raw_tables = _read_yaml(folder / "tables.yaml")
    raw_metrics = _read_yaml(folder / "metrics.yaml")
    synonyms = _read_yaml(folder / "synonyms.yaml")
    rules = _read_yaml(folder / "rules.yaml")

    tables = {}
    for name, spec in raw_tables.items():
        columns = tuple(
            Column(name=col, **{**c, "values": tuple(c.get("values", ()))})
            for col, c in spec["columns"].items()
        )
        tables[name] = Table(
            name=name,
            description=spec["description"],
            grain=spec["grain"],
            columns=columns,
            joins=tuple(spec.get("joins", ())),
            date_column=spec.get("date_column"),
        )
    metrics = {
        mid: Metric(
            id=mid,
            name=m["name"],
            description=m["description"],
            sql=m["sql"],
            tables=tuple(m["tables"]),
            unit=m["unit"],
            synonyms=tuple(synonyms["metrics"].get(mid, ())),
        )
        for mid, m in raw_metrics.items()
    }
    return SemanticModel(
        domain=rules["domain"],
        tables=tables,
        metrics=metrics,
        filters=synonyms.get("filters", {}),
        rules=tuple(rules["rules"]),
        as_of=rules["as_of"],
    )


def relative_dates(as_of: date) -> dict[str, str]:
    """Dates that phrases like 'last month' refer to, measured from the data's end."""
    last_end = as_of.replace(day=1) - timedelta(days=1)
    if (as_of + timedelta(days=1)).day == 1:  # the data ends on a month end
        last_end = as_of
    last_start = last_end.replace(day=1)
    prev_end = last_start - timedelta(days=1)
    return {
        "as_of": as_of.isoformat(),
        "last_month": last_start.strftime("%Y-%m"),
        "last_month_start": last_start.isoformat(),
        "last_month_end": last_end.isoformat(),
        "prev_month": prev_end.strftime("%Y-%m"),
        "prev_month_start": prev_end.replace(day=1).isoformat(),
        "prev_month_end": prev_end.isoformat(),
    }


def resolve_rules(model: SemanticModel, con: duckdb.DuckDBPyConnection) -> list[str]:
    """Business rules with their date placeholders filled in from the data."""
    sql = f"SELECT CAST(MAX({model.as_of['column']}) AS DATE) FROM {model.as_of['table']}"
    dates = relative_dates(con.cursor().execute(sql).fetchone()[0])
    resolved = []
    for rule in model.rules:
        for key, value in dates.items():
            rule = rule.replace("{" + key + "}", value)
        resolved.append(rule)
    return resolved
