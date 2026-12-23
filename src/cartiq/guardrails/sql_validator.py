"""Check LLM-written SQL before it runs. Nothing reaches DuckDB without passing here.

Rules:
  1. exactly one statement, and it must be a SELECT (or a UNION of SELECTs)
  2. only tables from the semantic layer (no files, system tables or table functions)
  3. person-level columns (customer_id, pincode) may be counted, but listed only in
     small rankings (at most MAX_PERSON_ROWS rows)
  4. a row LIMIT is always present

Error messages are written for the LLM: they are sent back so it can correct itself.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

from cartiq.config import SQL_ROW_LIMIT

DIALECT = "duckdb"
MAX_PERSON_ROWS = 20

FORBIDDEN = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.TruncateTable, exp.Command, exp.Copy, exp.Attach, exp.Detach, exp.Pragma, exp.Set,
    exp.Into,
)  # fmt: skip

# Aggregates that hide individual values.
MASKING_AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.ApproxDistinct)

# How a query exposes person-level columns.
HIDDEN = 0  # not at all, or only counted
LISTED = 1  # one value per row, so a small LIMIT keeps it harmless
PACKED = 2  # many values in one row (LIST, STRING_AGG, whole rows): a LIMIT does not help


class SQLValidationError(Exception):
    """The query breaks a guardrail."""


class PersonalDataError(SQLValidationError):
    """The query would list individual customers."""


@dataclass(frozen=True)
class ValidatedSQL:
    sql: str
    tables: tuple[str, ...]


def validate_sql(
    sql: str,
    schema: dict[str, dict[str, str]],
    sensitive_columns: set[str],
    row_limit: int = SQL_ROW_LIMIT,
) -> ValidatedSQL:
    """Return a safe, row-limited version of `sql`, or raise SQLValidationError."""
    tree = _parse_single_select(sql)
    tables = _check_tables(tree, set(schema))
    limit = _current_limit(tree)
    exposure = _person_data_exposure(tree, schema, sensitive_columns)
    if exposure == PACKED or (exposure == LISTED and (limit is None or limit > MAX_PERSON_ROWS)):
        raise PersonalDataError(
            f"The query lists individual customers ({', '.join(sorted(sensitive_columns))}). "
            f"Aggregate instead, or rank them with LIMIT {MAX_PERSON_ROWS} or less."
        )
    if limit is None or limit > row_limit:
        tree = tree.limit(row_limit)
    return ValidatedSQL(tree.sql(dialect=DIALECT, pretty=True), tables)


def _parse_single_select(sql: str) -> exp.Query:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect=DIALECT) if s is not None]
    except SqlglotError as exc:
        raise SQLValidationError(f"SQL syntax error: {str(exc)[:200]}") from exc
    if len(statements) != 1:
        raise SQLValidationError("Exactly one SQL statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation)) or tree.find(*FORBIDDEN):
        raise SQLValidationError("Only read-only SELECT queries are allowed.")
    return tree


def _check_tables(tree: exp.Query, allowed: set[str]) -> tuple[str, ...]:
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    used = set()
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if not isinstance(table.this, exp.Identifier) or table.db or table.catalog:
            raise SQLValidationError(
                f"'{table.sql(dialect=DIALECT)}' is not allowed. Use only: {_names(allowed)}."
            )
        if name in allowed:
            used.add(name)
        elif name not in cte_names:
            raise SQLValidationError(f"Unknown table '{name}'. Use only: {_names(allowed)}.")
    if not used:
        raise SQLValidationError(f"The query must read from one of: {_names(allowed)}.")
    return tuple(sorted(used))


def _names(tables: set[str]) -> str:
    return ", ".join(sorted(tables))


def _current_limit(tree: exp.Query) -> int | None:
    """The outer LIMIT, or None if it is absent or not a plain number."""
    limit = tree.args.get("limit")
    value = limit.expression if isinstance(limit, exp.Limit) else None
    return int(value.this) if isinstance(value, exp.Literal) and value.is_int else None


# ---------------------------------------------------------------------------
# Person-level data
# ---------------------------------------------------------------------------


def _person_data_exposure(
    tree: exp.Query, schema: dict[str, dict[str, str]], sensitive: set[str]
) -> int:
    """HIDDEN, LISTED or PACKED, for the columns the query returns."""
    if not sensitive:
        return HIDDEN
    if tree.find(exp.Columns):  # COLUMNS('regex') hides which columns are read
        return PACKED
    try:
        root = build_scope(qualify(tree.copy(), schema=schema, dialect=DIALECT))
    except SqlglotError:
        root = None
    if root is not None:
        return _scope_exposure(root, None, sensitive)
    # Column origins are unclear, so check every column by name instead.
    if tree.find(exp.Star):
        return LISTED
    return max((_column_exposure(c, sensitive) for c in tree.find_all(exp.Column)), default=HIDDEN)


def _column_exposure(column: exp.Column, sensitive: set[str]) -> int:
    if column.name.lower() not in sensitive or column.find_ancestor(*MASKING_AGGREGATES):
        return HIDDEN
    return PACKED if column.find_ancestor(exp.AggFunc, exp.Anonymous) else LISTED


def _scope_exposure(scope: Scope, output: str | None, sensitive: set[str]) -> int:
    """Trace output columns (all of them, or just `output`) back to their base tables."""
    if scope.set_operation_scopes:
        return max(_scope_exposure(s, None, sensitive) for s in scope.set_operation_scopes)
    worst = HIDDEN
    for projection in scope.expression.selects:
        if output and projection.alias_or_name != output:
            continue
        if projection.find(exp.TableColumn):  # SELECT t FROM t returns whole rows
            return PACKED
        for column in projection.find_all(exp.Column):
            if column.find_ancestor(*MASKING_AGGREGATES):
                continue
            if not column.table and column.name in scope.sources:
                return PACKED
            source = scope.sources.get(column.table)
            if isinstance(source, Scope):
                level = _scope_exposure(source, column.name, sensitive)
                if level == LISTED and column.find_ancestor(exp.AggFunc, exp.Anonymous):
                    level = PACKED
            else:
                level = _column_exposure(column, sensitive)
            worst = max(worst, level)
    return worst
