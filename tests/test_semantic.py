"""The semantic layer must match the real tables, or the agent writes wrong SQL."""

from datetime import date

from cartiq.semantic.model import load_semantic_model, relative_dates

MODEL = load_semantic_model()


def test_every_documented_column_exists(store):
    for table in MODEL.tables.values():
        actual = {r[0] for r in store.cursor().execute(f"DESCRIBE {table.name}").fetchall()}
        assert {c.name for c in table.columns} == actual, table.name


def test_documented_values_match_the_data(store):
    for table in MODEL.tables.values():
        for column in (c for c in table.columns if c.values):
            sql = f"SELECT DISTINCT {column.name} FROM {table.name} WHERE {column.name} IS NOT NULL"
            actual = {r[0] for r in store.cursor().execute(sql).fetchall()}
            assert actual == set(column.values), f"{table.name}.{column.name}"


def test_every_metric_runs(store):
    for metric in MODEL.metrics.values():
        sql = f"SELECT {metric.sql} FROM {', '.join(metric.tables)}"
        assert store.cursor().execute(sql).fetchone()[0] is not None, metric.id


def test_every_filter_runs(store):
    for phrase, condition in MODEL.filters.items():
        table = condition.removeprefix("NOT ").split(".")[0]
        sql = f"SELECT COUNT(*) FROM {table} WHERE {condition}"
        assert store.cursor().execute(sql).fetchone()[0] > 0, phrase


def test_synonyms_find_metrics_as_whole_words():
    assert "gmv" in MODEL.match_synonyms("total sales by city")[0]
    assert "roas" in MODEL.match_synonyms("marketing ROI per campaign")[0]
    assert MODEL.match_synonyms("overspending habits")[0] == []


def test_last_month_is_the_last_complete_month():
    dates = relative_dates(date(2024, 11, 4))
    assert (dates["last_month_start"], dates["last_month_end"]) == ("2024-10-01", "2024-10-31")
    assert dates["prev_month"] == "2024-09"
    assert relative_dates(date(2024, 11, 30))["last_month"] == "2024-11"
