"""Chart rules."""

import pandas as pd

from cartiq.tools.charts import label, make_chart

TREND = pd.DataFrame({"year_month": ["2024-08", "2024-09"], "gmv": [1.0, 2.0]})
RANKING = pd.DataFrame({"category": ["A", "B"], "gmv": [2.0, 1.0], "orders": [5, 4]})


def test_time_becomes_a_line_and_categories_become_bars():
    assert make_chart(TREND)["data"][0]["type"] == "scatter"
    bar = make_chart(RANKING)["data"]
    assert (bar[0]["type"], bar[0]["orientation"], len(bar)) == ("bar", "h", 1)


def test_a_second_text_column_becomes_the_colour():
    df = pd.DataFrame(
        {"month": ["1", "1", "2", "2"], "channel": ["App", "SMS"] * 2, "spend": [1.0, 2, 3, 4]}
    )
    assert [t["name"] for t in make_chart(df)["data"]] == ["App", "SMS"]


def test_no_chart_when_it_would_not_help():
    assert make_chart(RANKING.head(1)) is None
    assert make_chart(RANKING, "none") is None
    assert make_chart(pd.DataFrame({"a": ["x", "y"], "b": ["p", "q"]})) is None
    many = pd.DataFrame({"product": [str(i) for i in range(50)], "units": range(50)})
    assert make_chart(many) is None


def test_labels_are_readable():
    assert label("on_time_pct") == "On time %"
