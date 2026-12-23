"""Check that every number in the written insight comes from the query results.

LLMs sometimes miscalculate or invent figures. Each number in the text must match a
value in the results, a difference between two values of one column, or a column
total. If one does not, the agent drops the text and states the result directly.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from cartiq.tools.charts import label

NUMBER = re.compile(
    r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?:\s?(crore|cr|lakh|million|mn|thousand|k|m|l)\b)?",
    re.IGNORECASE,
)
SCALE = {
    "crore": 1e7, "cr": 1e7, "lakh": 1e5, "l": 1e5,
    "million": 1e6, "mn": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3,
}  # fmt: skip
MAX_PAIRWISE_ROWS = 60


def key_facts(df: pd.DataFrame) -> str:
    """Highest, lowest, first and last value of each measure, calculated here.

    Models often misread which row is the highest. Giving them the answer means they
    only have to phrase it.
    """
    if len(df) < 2 or pd.api.types.is_float_dtype(df.iloc[:, 0]):
        return ""
    names = df.iloc[:, 0].astype(str)
    lines = []
    for column in df.columns[1:]:
        values = df[column]
        if not pd.api.types.is_numeric_dtype(values) or values.isna().any():
            continue
        spots = {"highest": values.argmax(), "lowest": values.argmin(), "first": 0, "last": -1}
        facts = [f"{k} {_format(values.iloc[i])} ({names.iloc[i]})" for k, i in spots.items()]
        lines.append(f"{column}: " + ", ".join(facts))
    return "\n".join(lines)


def tidy_numbers(text: str) -> str:
    """Some models group digits with thin or non-breaking spaces. Use commas instead."""
    return re.sub(r"(?<=\d)[\u00a0\u2009\u202f](?=\d{3}\b)", ",", text)


def ungrounded_numbers(text: str, question: str, results: list[pd.DataFrame]) -> list[str]:
    """Numbers in `text` that cannot be traced to the results or the question."""
    known = _known_values(results)
    # Dates and labels such as '2024-10' or '11-15 min' are compared as text.
    context = question + " " + " ".join(df.to_csv(index=False) for df in results)
    context_numbers = {m.group().strip() for m in re.finditer(r"\d+", context)}
    missing = []
    for match in NUMBER.finditer(text):
        token = match.group().strip()
        unit = (match.group(1) or "").lower()
        digits = token[: len(token) - len(match.group(1) or "")].strip()
        value = abs(float(digits.replace(",", ""))) * SCALE.get(unit, 1)
        is_small_count = value <= 10 and value == int(value) and not unit
        if is_small_count or digits.lstrip("0-") in {n.lstrip("0") for n in context_numbers}:
            continue
        decimals = len(digits.partition(".")[2])
        rounding = 0.5 * 10**-decimals * SCALE.get(unit, 1)
        tolerance = max(rounding * 1.01, 0.001 * value)
        if known.size == 0 or np.min(np.abs(known - value)) > tolerance:
            missing.append(token)
    return missing


def _known_values(results: list[pd.DataFrame]) -> np.ndarray:
    values: list[np.ndarray] = []
    for df in results:
        values.append(np.array([len(df)], dtype=float))
        for column in df.select_dtypes("number").columns:
            cells = df[column].dropna().to_numpy(dtype=float)
            values += [np.abs(cells), np.array([abs(cells.sum())])]
            if len(cells) <= MAX_PAIRWISE_ROWS:
                values.append(np.abs(cells[:, None] - cells[None, :]).ravel())
    return np.concatenate(values) if values else np.array([])


def plain_summary(results: list[pd.DataFrame]) -> str:
    """A deterministic one-line answer, used when the written insight is not usable."""
    df = results[0]
    if df.empty:
        return "No data matches this question."
    first = ", ".join(f"{label(str(c))}: {_format(v)}" for c, v in df.iloc[0].items())
    if len(df) == 1:
        return f"{first}."
    return (
        f"The query returned {len(df)} rows. The first one is {first}. See the table for the rest."
    )


def _format(value: object) -> str:
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return f"{value:,}"
    if isinstance(value, (float, np.floating)):
        return f"{value:,.2f}"
    return str(value.date()) if isinstance(value, pd.Timestamp) else str(value)
