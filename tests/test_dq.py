"""Data quality checks: the SQL catches what it should."""

from __future__ import annotations

import pytest

from cartiq.pipeline.dq import Check, CheckResult, consistency_checks, render_report


def _check(name: str) -> Check:
    return next(c for c in consistency_checks() if c.name.startswith(name))


@pytest.mark.spark
def test_on_time_grace_rule_flags_inconsistent_rows(spark):
    spark.createDataFrame(
        [(1, 3.0), (1, 5.0), (0, 6.0), (1, 9.0)],  # last row: late but flagged on time
        "is_on_time int, delay_minutes double",
    ).createOrReplaceTempView("fact_orders")
    check = _check("is_on_time")
    assert spark.sql(check.failing_sql).first()[0] == 1
    assert spark.sql(check.total_sql).first()[0] == 4


def test_status_depends_on_severity() -> None:
    error = Check("x", "c", "error", "", "")
    warn = Check("y", "c", "warn", "", "")
    assert CheckResult(error, 0, 10).status == "PASS"
    assert CheckResult(error, 1, 10).status == "FAIL"
    assert CheckResult(warn, 1, 10).status == "WARN"


def test_report_lists_failures_first() -> None:
    results = [
        CheckResult(Check("ok check", "c", "error", "", ""), 0, 10),
        CheckResult(Check("bad check", "c", "error", "", ""), 2, 10),
    ]
    report = render_report(results, "run1", "full")
    assert report.index("bad check") < report.index("ok check")
    assert "1 pass, 0 warn, 1 fail" in report
