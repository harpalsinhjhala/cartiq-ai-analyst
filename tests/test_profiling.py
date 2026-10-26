"""Smoke tests for the Phase 0 data profiler."""

from cartiq.profiling.profile_data import build_report, check_foreign_keys, load_raw_tables


def test_all_raw_tables_load() -> None:
    tables = load_raw_tables()
    assert set(tables) == {
        "dim_customer",
        "dim_product",
        "fact_orders",
        "fact_inventory",
        "fact_marketing",
    }


def test_foreign_keys_resolve() -> None:
    results = check_foreign_keys(load_raw_tables())
    assert all(r.status == "PASS" for r in results)


def test_report_builds() -> None:
    report = build_report(load_raw_tables())
    assert report.startswith("# Auto-generated data profile")
