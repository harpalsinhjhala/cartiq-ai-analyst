"""The scoring must be strict about values and relaxed about names and order."""

import pandas as pd

from cartiq.evaluation.compare import results_match

EXPECTED = pd.DataFrame({"category": ["A", "B"], "gmv": [100.5, 200.25]})


def test_names_order_rounding_and_extra_columns_do_not_matter():
    actual = pd.DataFrame({"sales": [200.3, 100.5], "x": [1, 2], "cat": ["b", "a"]})
    assert results_match(actual, EXPECTED)


def test_wrong_values_pairs_rows_or_scale_fail():
    assert not results_match(EXPECTED.assign(gmv=[100.5, 210.0]), EXPECTED)
    assert not results_match(EXPECTED.assign(gmv=[200.25, 100.5]), EXPECTED)
    assert not results_match(EXPECTED.head(1), EXPECTED)
    assert not results_match(pd.DataFrame({"p": [0.694]}), pd.DataFrame({"p": [69.4]}))


def test_counts_must_be_exact():
    assert not results_match(pd.DataFrame({"n": [1001]}), pd.DataFrame({"n": [1000]}))


def test_only_correct_rounding_is_accepted():
    roas = pd.DataFrame({"roas": [1.936]})
    assert results_match(pd.DataFrame({"r": [1.94]}), roas)
    assert not results_match(pd.DataFrame({"r": [1.95]}), roas)


def test_labels_can_be_ignored_for_periods():
    actual = pd.DataFrame({"month": ["Oct", "Sep"], "gmv": [200.25, 100.5]})
    assert results_match(actual, EXPECTED, ignore_labels=True)
