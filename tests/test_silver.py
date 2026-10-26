"""Silver cleaning and validation rules."""

from __future__ import annotations

import pytest

from cartiq.pipeline.silver import deduplicate, to_silver
from cartiq.pipeline.tables import DIM_CUSTOMER, FACT_MARKETING, FACT_ORDERS

pytestmark = pytest.mark.spark


def customer_row(**overrides) -> dict:
    row = {
        "customer_id": "1",
        "city": "Pune",
        "pincode": "411001",
        "registration_date": "2023-05-01",
        "customer_segment": "Premium",
        "first_order_date": "2023-06-01",
    }
    return {**row, **overrides}


def order_row(**overrides) -> dict:
    row = {
        "order_id": "100",
        "customer_id": "1",
        "product_id": "10",
        "order_date": "2024-01-05",
        "order_hour": "8",
        "day_part": "Morning (6–11)",
        "day_part_sort": "2",
        "payment_method": "UPI",
        "delivery_status": "On Time",
        "delivery_status_sort": "1",
        "is_on_time": "1",
        "delay_reason": None,
        "promised_minutes": "15",
        "delivery_minutes": "14",
        "delivery_time_band": "11–15 min",
        "delivery_time_band_sort": "2",
        "delay_minutes": "-1",
        "distance_km": "1.2",
        "quantity": "2",
        "order_total": "250.50",
        "gross_margin": "50.10",
        "rating": "4",
        "feedback_category": "Delivery",
        "sentiment": "Positive",
    }
    return {**row, **overrides}


def test_customer_text_trimmed_and_flags_added(bronze_frame):
    bronze = bronze_frame([customer_row(city="  Khora  ", pincode="666")])
    row = to_silver(bronze, DIM_CUSTOMER).valid.first()
    assert row["city"] == "Khora"
    assert row["pincode"] == "666"  # kept as text, not padded
    assert row["pincode_valid"] is False
    assert row["has_ordered"] is True
    assert row["registered_after_first_order"] is False


def test_unparseable_date_is_rejected_with_reason(bronze_frame):
    bronze = bronze_frame(
        [customer_row(), customer_row(customer_id="2", registration_date="31/02/2024")]
    )
    result = to_silver(bronze, DIM_CUSTOMER)
    assert result.valid.count() == 1
    reason = result.rejects.first()["reject_reason"]
    assert "unparseable registration_date" in reason


def test_order_rules_and_foreign_keys(spark, bronze_frame):
    customers = spark.createDataFrame([(1,)], "customer_id bigint")
    products = spark.createDataFrame([(10,)], "product_id bigint")
    bronze = bronze_frame(
        [
            order_row(order_id="1"),
            order_row(order_id="2", quantity="-1"),
            order_row(order_id="3", customer_id="999"),
        ]
    )
    result = to_silver(bronze, FACT_ORDERS, {"dim_customer": customers, "dim_product": products})
    assert [r["order_id"] for r in result.valid.collect()] == [1]
    reasons = {r["reject_reason"] for r in result.rejects.collect()}
    assert reasons == {"quantity <= 0", "orphan customer_id"}


def test_en_dash_labels_get_ascii_codes(spark, bronze_frame):
    customers = spark.createDataFrame([(1,)], "customer_id bigint")
    products = spark.createDataFrame([(10,)], "product_id bigint")
    bronze = bronze_frame([order_row()])
    row = to_silver(bronze, FACT_ORDERS, {"dim_customer": customers, "dim_product": products})
    row = row.valid.first()
    assert row["day_part"] == "Morning"
    assert row["day_part_label"] == "Morning (6–11)"
    assert row["delivery_time_band"] == "11-15 min"


def test_marketing_columns_renamed(bronze_frame):
    bronze = bronze_frame(
        [
            {
                "campaign_id": "5",
                "campaign_name": "Flash Sale",
                "date": "2024-01-01",
                "target_audience": "All",
                "channel": "App",
                "impressions": "1000",
                "clicks": "100",
                "conversions": "10",
                "spend": "500.00",
                "revenue_generated": "1500.00",
                "roas": "2.10",
            }
        ]
    )
    row = to_silver(bronze, FACT_MARKETING).valid.first()
    assert row["campaign_row_id"] == 5
    assert float(row["roas_reported"]) == 2.10
    assert "roas" not in row.asDict()


def test_deduplicate_keeps_latest_ingest(bronze_frame):
    old = bronze_frame([customer_row(city="Old")], ingested_at="2024-01-01")
    new = bronze_frame([customer_row(city="New")], ingested_at="2024-02-01")
    result = deduplicate(old.unionByName(new), ("customer_id",))
    assert [r["city"] for r in result.collect()] == ["New"]
