"""Gold builders."""

from __future__ import annotations

from datetime import date

import pytest

from cartiq.pipeline import gold

pytestmark = pytest.mark.spark


def test_dim_date_iso_day_of_week(spark):
    rows = {r["date"]: r for r in gold.build_dim_date(spark, "2024-11-03", "2024-11-04").collect()}
    sunday, monday = rows[date(2024, 11, 3)], rows[date(2024, 11, 4)]
    assert (sunday["day_name"], sunday["day_of_week"], sunday["is_weekend"]) == ("Sunday", 7, True)
    assert (monday["day_name"], monday["day_of_week"], monday["is_weekend"]) == ("Monday", 1, False)
    assert monday["year_month"] == "2024-11"


def test_customer_order_sequence(spark):
    columns = [
        "order_id", "customer_id", "product_id", "order_date", "order_hour", "day_part",
        "day_part_label", "day_part_sort", "payment_method", "delivery_status",
        "delivery_status_sort", "is_on_time", "delay_reason", "promised_minutes",
        "delivery_minutes", "delay_minutes", "delivery_time_band", "delivery_time_band_label",
        "delivery_time_band_sort", "distance_km", "quantity", "order_total", "gross_margin",
        "rating", "feedback_category", "sentiment",
    ]  # fmt: skip

    def order(order_id, customer_id, day, hour):
        values = dict.fromkeys(columns)
        values.update(order_id=order_id, customer_id=customer_id, order_date=day, order_hour=hour)
        return tuple(values[c] for c in columns)

    schema = ", ".join(
        f"{c} {'bigint' if c.endswith('_id') else 'date' if c == 'order_date' else 'int' if c == 'order_hour' else 'string'}"  # noqa: E501
        for c in columns
    )
    orders = spark.createDataFrame(
        [
            order(3, 1, date(2024, 1, 2), 9),
            order(1, 1, date(2024, 1, 1), 20),
            order(2, 1, date(2024, 1, 1), 8),
            order(4, 2, date(2024, 1, 5), 8),
        ],
        schema,
    )
    result = {r["order_id"]: r for r in gold.build_fact_orders(orders).collect()}
    assert [result[i]["customer_order_seq"] for i in (2, 1, 3)] == [1, 2, 3]
    assert result[2]["is_first_order"] and result[4]["is_first_order"]
    assert not result[3]["is_first_order"]


def test_campaign_aggregate_is_additive(spark):
    marketing = spark.createDataFrame(
        [
            ("Flash Sale", date(2024, 1, 1), 1000, 100, 10, 500.0, 1000.0),
            ("Flash Sale", date(2024, 1, 2), 2000, 300, 20, 1500.0, 1500.0),
        ],
        "campaign_name string, date date, impressions bigint, clicks bigint, "
        "conversions bigint, spend double, revenue_generated double",
    )
    row = gold.build_agg_campaign_performance(marketing).first()
    assert (row["active_days"], row["clicks"], row["spend"]) == (2, 400, 2000.0)
    # ROAS from the aggregate = 2500 / 2000 = 1.25; averaging daily ROAS would give 1.5.
    assert row["revenue_generated"] / row["spend"] == 1.25
