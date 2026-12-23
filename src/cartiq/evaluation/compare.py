"""Decide whether the agent's result equals the expected result.

Column names and column order are ignored, because "gmv" and "total_sales" are both
fine. Extra columns are allowed, missing ones are not. Row order is ignored. Counts must
be exact; other numbers must be the expected value, correctly rounded to one decimal or
more. 1.94 matches 1.936, 1.95 does not, and 0.69 never matches 69%.
"""

from __future__ import annotations

from itertools import permutations

import pandas as pd


def results_match(
    actual: pd.DataFrame, expected: pd.DataFrame, ignore_labels: bool = False
) -> bool:
    """True if every expected column is found in `actual` with the same rows.

    `ignore_labels` compares only the numeric measures. It is used where the same
    period can be written in many ways ('2024-10', 'October', 2024-10-01).
    """
    if ignore_labels:
        expected = expected.iloc[:, 1:]
    if len(actual) != len(expected):
        return False
    if len(expected.columns) > len(actual.columns):
        return False
    wanted = [expected.iloc[:, i].tolist() for i in range(len(expected.columns))]
    found = [actual.iloc[:, i].tolist() for i in range(len(actual.columns))]
    return any(
        _same_rows(list(zip(*choice, strict=True)), list(zip(*wanted, strict=True)))
        for choice in permutations(found, len(wanted))
        if all(_same_values(a, b) for a, b in zip(choice, wanted, strict=True))
    )


def _same_values(actual: list, expected: list) -> bool:
    """Quick check of one column, ignoring row order, to skip hopeless pairings."""
    return all(any(_equal(a, e) for a in actual) for e in expected)


def _same_rows(actual: list[tuple], expected: list[tuple]) -> bool:
    remaining = list(actual)
    for row in expected:
        match = next(
            (r for r in remaining if all(_equal(a, e) for a, e in zip(r, row, strict=True))), None
        )
        if match is None:
            return False
        remaining.remove(match)
    return True


def _equal(actual: object, expected: object) -> bool:
    if pd.isna(actual) or pd.isna(expected):
        return bool(pd.isna(actual) and pd.isna(expected))
    try:
        a, e = float(actual), float(expected)
    except (TypeError, ValueError):
        return str(actual).strip().lower() == str(expected).strip().lower()
    decimals = next((d for d in range(1, 7) if abs(a - round(a, d)) < 1e-9), 7)
    return abs(a - e) <= 0.5 * 10**-decimals + 1e-9 * abs(e) if e % 1 else a == e
