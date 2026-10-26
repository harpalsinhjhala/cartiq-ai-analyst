# Data Model (Gold layer)

A star schema with three fact tables sharing conformed dimensions, plus three aggregate tables. It's built by `src/cartiq/pipeline/gold.py` and served read-only through DuckDB (`src/cartiq/serving/duckdb_store.py`).

## ER diagram

```mermaid
erDiagram
    dim_customer ||--o{ fact_orders : "customer_id"
    dim_product  ||--o{ fact_orders : "product_id"
    dim_date     ||--o{ fact_orders : "date = order_date"
    dim_product  ||--o{ fact_inventory : "product_id"
    dim_date     ||--o{ fact_inventory : "date"
    dim_date     ||--o{ fact_marketing : "date"
    dim_product  ||--o{ agg_inventory_health : "product_id"

    dim_customer {
        bigint customer_id PK
        string city
        string pincode
        boolean pincode_valid
        string customer_segment
        date registration_date
        date first_order_date
        boolean has_ordered
        boolean registered_after_first_order
    }
    dim_product {
        bigint product_id PK
        string product_name
        string category
        string brand
        decimal price
        decimal mrp
        decimal discount_pct
        decimal margin_pct
        int shelf_life_days
        int min_stock_level
        int max_stock_level
    }
    dim_date {
        date date PK
        int year
        int quarter
        int month
        string month_name
        string year_month
        date month_start
        int week_of_year
        string day_name
        int day_of_week
        boolean is_weekend
    }
    fact_orders {
        bigint order_id PK
        bigint customer_id FK
        bigint product_id FK
        date order_date FK
        int order_hour
        string day_part
        string payment_method
        string delivery_status
        int is_on_time
        double delay_minutes
        double delivery_minutes
        int quantity
        decimal order_total
        decimal gross_margin
        int rating
        string sentiment
        int customer_order_seq
        boolean is_first_order
    }
    fact_inventory {
        bigint product_id PK, FK
        date date PK, FK
        int stock_received
        int damaged_stock
        boolean damage_exceeds_received
    }
    fact_marketing {
        string campaign_name PK
        date date PK, FK
        bigint campaign_row_id
        string channel
        string target_audience
        bigint impressions
        bigint clicks
        bigint conversions
        decimal spend
        decimal revenue_generated
    }
    agg_daily_sales {
        date order_date PK
        string category PK
        bigint order_count
        decimal gmv
    }
    agg_campaign_performance {
        string campaign_name PK
        string year_month PK
        decimal spend
        decimal revenue_generated
    }
    agg_inventory_health {
        bigint product_id PK, FK
        string year_month PK
        bigint stock_received
        bigint damaged_stock
        bigint units_sold
    }
```

The diagram shows the key columns. Full column lists are below.

## Tables, grain and keys

| Table | Grain (one row = …) | Primary key | Rows |
|---|---|---|---|
| `dim_customer` | a customer | `customer_id` | 2,500 |
| `dim_product` | a product SKU | `product_id` | 268 |
| `dim_date` | a calendar day, 1 Jan 2023 → 5 Nov 2024 | `date` | 675 |
| `fact_orders` | an order (each order has exactly one product) | `order_id` | 5,000 |
| `fact_inventory` | a product on a day it had an inventory movement | `product_id, date` | 75,172 |
| `fact_marketing` | a campaign on a day | `campaign_name, date` | 5,400 |
| `agg_daily_sales` | a day × product category | `order_date, category` | 3,505 |
| `agg_campaign_performance` | a campaign × calendar month | `campaign_name, year_month` | 189 |
| `agg_inventory_health` | a product × calendar month | `product_id, year_month` | 5,620 |

**Natural keys, not surrogate keys.** The source IDs are stable and unique, and dimensions are Type 1 (overwrite on change, no history). Surrogate keys would add a lookup step without adding value. If history is needed later (e.g. a customer's segment over time), `dim_customer` becomes SCD Type 2 with a `customer_sk` surrogate key. See `docs/DECISIONS.md`.

**Marketing has no campaign dimension.** Only `campaign_name` identifies a campaign, and `channel` / `target_audience` change from day to day within a campaign, so they belong on the fact. `campaign_row_id` is the source's per-row id, kept for lineage.

## Column notes

### fact_orders
| Column | Meaning |
|---|---|
| `order_total` | Order value in ₹, the **GMV source of truth**. It doesn't equal catalogue `price × quantity` in this dataset (DATA_PROFILE §3.3). |
| `gross_margin` | ₹ margin = `order_total × margin_pct / 100` (verified exact) |
| `is_on_time` | 1 if delivered **≤ 5 minutes** after the promised time (grace window, DATA_PROFILE §3.1) |
| `delay_minutes` | `delivery_minutes − promised_minutes`; negative = early |
| `delivery_status` | On Time (delay ≤ 5) / Slightly Delayed (6–15) / Significantly Delayed (> 15) |
| `day_part` | ASCII code: Late Night (0–5h), Morning (6–11h), Afternoon (12–16h), Evening (17–20h), Night (21–23h) |
| `day_part_label`, `delivery_time_band_label` | Original display labels with en dashes, e.g. `Morning (6–11)` |
| `delivery_time_band` | ASCII band: `<=10 min`, `11-15 min`, `16-20 min`, `21-30 min`, `30+ min` |
| `*_sort` | BI sort keys. Use only in `ORDER BY`, never as a dimension or measure |
| `customer_order_seq` | 1 = the customer's first order, 2 = second, … (by date, hour, order id) |
| `is_first_order` | `customer_order_seq = 1`; drives new vs returning analysis |
| `delay_reason` | Only value is `Traffic`; NULL when on time |

### fact_inventory
`damaged_stock` is only ever 0 or 2, and on 39% of rows it's greater than `stock_received` (DATA_PROFILE §3.4). `damage_exceeds_received` flags those rows. Damaged % should only be computed on aggregates: `SUM(damaged_stock) / SUM(stock_received)`.

### fact_marketing
There is **no ROAS column on purpose.** The source `roas` column doesn't equal revenue ÷ spend (correlation 0.000), so it stays in Silver as `roas_reported` for lineage only. ROAS = `SUM(revenue_generated) / SUM(spend)`.

### Aggregates
The aggregates hold **only additive measures** (sums and counts), never pre-computed ratios. Any ratio is rebuilt from them as a ratio of sums, so it is correct at any grain:

| Metric | From `agg_daily_sales` |
|---|---|
| AOV | `SUM(gmv) / SUM(order_count)` |
| On-time % | `SUM(on_time_orders) / SUM(order_count)` |
| Avg delivery minutes | `SUM(total_delivery_minutes) / SUM(order_count)` |
| Avg rating | `SUM(total_rating) / SUM(rated_orders)` |

`agg_inventory_health.units_sold` comes from `fact_orders`. The full outer join keeps product-months that have sales but no inventory rows, and the reverse.

## Lineage

```mermaid
flowchart LR
    raw[data/raw/*.csv] --> bronze[Bronze<br/>raw strings +<br/>_ingested_at, _source_file]
    bronze --> silver[Silver<br/>typed, trimmed, flagged,<br/>deduplicated]
    bronze --> rejects[silver/_rejects<br/>row + reason]
    silver --> gold[Gold<br/>star schema +<br/>aggregates]
    gold --> dq{DQ gate<br/>63 SQL checks}
    dq --> duckdb[DuckDB views<br/>read-only serving]
    duckdb --> agent[CartIQ agent]
```

## Incremental refresh

`python -m cartiq.pipeline.run --incremental <file>` processes only the new file:

1. **Bronze:** append (keeps every file ever received).
2. **Silver:** clean the batch, then `MERGE` on the primary key. Corrections update rows in place; new rows are inserted.
3. **Gold facts:** `MERGE`. For `fact_orders`, the full order history of every customer in the batch is recomputed first, so `customer_order_seq` stays correct.
4. **Gold aggregates:** recompute only the affected dates and months, and swap them in atomically with Delta `replaceWhere`.
5. **DQ gate:** the same 63 checks as a full load.

Evidence from a real run: [dq/INCREMENTAL_DEMO.md](dq/INCREMENTAL_DEMO.md).

**Known limitation:** `dim_customer.first_order_date` and `has_ordered` come from the source file, so they don't change when a new order arrives for a customer who had never ordered. `fact_orders.is_first_order` is always correct, because it is recomputed from order history. Use it for new vs returning.
