"""Pick and draw a chart for a query result, with fixed rules instead of an LLM.

The first column is the axis, the first measure is plotted. A second measure with a
different unit would need a second y-axis, which misleads readers, so it stays in
the table. Colours are a palette checked for colour-blind safety, in fixed order.
"""

from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
from pandas.api import types as pdt

CHART_TYPES = ("auto", "line", "bar", "none")
PALETTE = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
TEXT, MUTED, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
MAX_BARS = 30
TIME_NAMES = ("date", "month", "year", "week", "quarter", "day", "hour")


def make_chart(df: pd.DataFrame, chart_type: str = "auto", title: str = "") -> dict | None:
    """Return a Plotly figure as a dict, or None if a chart would not help."""
    if chart_type == "none" or len(df) < 2 or len(df.columns) < 2:
        return None
    x = df.columns[0]
    measures = [c for c in df.columns[1:] if _is_measure(df, c)]
    if not measures or (pdt.is_float_dtype(df[x]) and not _is_time(df, x)):
        return None
    y = measures[0]
    series = _series_column(df, x)
    kind = chart_type if chart_type in ("line", "bar") else ("line" if _is_time(df, x) else "bar")
    if kind == "bar" and (df[x].nunique() > MAX_BARS):
        return None
    if series is None and df[x].duplicated().any():
        return None  # several rows per axis value and no way to tell them apart

    if not title or len(measures) > 1:
        title = f"{label(y)} by {label(x).lower()}"  # name only what is drawn
    figure = go.Figure()
    horizontal = kind == "bar" and not _is_time(df, x) and series is None
    groups = [(None, df)] if series is None else list(df.groupby(series, sort=False))
    for color, (name, rows) in zip(PALETTE, groups, strict=False):
        figure.add_trace(_trace(kind, rows, x, y, name, color, horizontal))
    _style(figure, title, x, y, horizontal, len(groups) > 1, df[x].nunique())
    return json.loads(figure.to_json())


def label(column: str) -> str:
    """'on_time_pct' -> 'On time %'."""
    words = column.replace("_", " ").strip()
    words = words[:1].upper() + words[1:]
    return words.replace(" pct", " %").replace("Gmv", "GMV").replace("Roas", "ROAS")


def _is_measure(df: pd.DataFrame, column: str) -> bool:
    is_number = pdt.is_numeric_dtype(df[column]) and not pdt.is_bool_dtype(df[column])
    return is_number and not column.endswith(("_id", "_sort"))


def _is_time(df: pd.DataFrame, column: str) -> bool:
    named = column.lower().split("_")[-1] in TIME_NAMES
    return pdt.is_datetime64_any_dtype(df[column]) or named


def _series_column(df: pd.DataFrame, x: str) -> str | None:
    """A second text column with few values becomes the colour."""
    for column in df.columns[1:]:
        if not pdt.is_numeric_dtype(df[column]) and 2 <= df[column].nunique() <= len(PALETTE):
            return column if not df.duplicated([x, column]).any() else None
    return None


def _trace(kind, rows, x, y, name, color, horizontal):
    common = {"name": "" if name is None else str(name), "x": rows[x].tolist()}
    common["y"] = rows[y].tolist()
    if kind == "line":
        mode = "lines+markers" if len(rows) <= 40 else "lines"
        marker = {"size": 8, "color": color, "line": {"width": 2, "color": SURFACE}}
        return go.Scatter(mode=mode, line={"width": 2, "color": color}, marker=marker, **common)
    if horizontal:
        common["x"], common["y"] = common["y"], [str(v) for v in common["x"]]
    marker = {"color": color, "cornerradius": 4}
    text = common["x"] if horizontal and len(rows) <= 12 else None
    return go.Bar(
        orientation="h" if horizontal else "v",
        marker=marker,
        text=text,
        texttemplate="%{text:,.4~g}" if text and max(map(abs, text)) < 1000 else "%{text:,.3~s}",
        textposition="outside",
        cliponaxis=False,
        **common,
    )


def _style(figure, title, x, y, horizontal, legend, categories) -> None:
    height = max(260, 34 * categories + 90) if horizontal else 380
    axis = {"gridcolor": GRID, "gridwidth": 1, "zeroline": False, "tickfont": {"color": MUTED}}
    figure.update_layout(
        title={"text": title, "font": {"size": 15, "color": TEXT}},
        height=height,
        margin={"l": 10, "r": 40, "t": 50, "b": 10},
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        font={"family": "system-ui, sans-serif", "color": TEXT},
        showlegend=legend,
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0},
        hovermode="closest" if horizontal else "x unified",
        bargap=0.35,
        barcornerradius=4,
    )
    value_axis = {**axis, "title": {"text": label(y), "font": {"color": MUTED}}}
    category_axis = {**axis, "showgrid": False, "title": {"text": label(x)}, "automargin": True}
    if horizontal:
        category_axis |= {"autorange": "reversed", "title": None, "type": "category"}
        figure.update_layout(xaxis=value_axis, yaxis=category_axis)
    else:
        figure.update_layout(xaxis=category_axis, yaxis=value_axis)
