# Data Profile: CartIQ raw data

The numbers below come from `python -m cartiq.profiling.profile_data`, which regenerates [profile/AUTO_PROFILE.md](profile/AUTO_PROFILE.md) (full per-column stats and value lists). This file is the human interpretation: what each finding means and what the pipeline will do about it.

Profiled: 26 Oct 2026, on the 5 CSVs in `data/raw/`.

## 1. Tables at a glance

| Table | Rows | Cols | Grain | Key |
|---|---|---|---|---|
| dim_customer | 2,500 | 6 | one customer | customer_id |
| dim_product | 268 | 10 | one product (SKU) | product_id |
| fact_orders | 5,000 | 24 | one order (single product per order) | order_id |
| fact_inventory | 75,172 | 4 | one product per day | (product_id, date) |
| fact_marketing | 5,400 | 11 | one campaign per day | (campaign_name, date) — see 3.6 |

**Date range:** 16 Mar 2023 → 4 Nov 2024 for orders (600 distinct days). Inventory and marketing run one day later (17 Mar 2023 → 5 Nov 2024).

**Volume:** about 8 orders a day and about 250 a month. Mar 2023 (partial, 120 orders) and Nov 2024 (4 days, 30 orders) are incomplete months.

## 2. What is clean

- All primary keys are unique and non-null. There are no fully duplicated rows.
- Foreign keys resolve 100%: every order's customer and product exist, and so does every inventory product.
- No negative amounts, quantities, minutes or distances. Ratings are all 1–5.
- `delay_minutes = delivery_minutes − promised_minutes` holds exactly.
- `gross_margin = order_total × margin_pct / 100` holds exactly, so margin is reliable.
- `delivery_status`, `day_part`, `delivery_time_band` and `sentiment` are all consistent with their underlying numeric columns (rules in 3.1 and 3.7).
- `delay_reason` is populated if and only if the order is late. Its only value is "Traffic".
- Marketing funnel is consistent: impressions ≥ clicks ≥ conversions on every row.

## 3. Findings that affect the design

### 3.1 On-time uses a 5-minute grace window (business rule, not a defect)
1,568 orders (31%) are flagged `is_on_time = 1` although `delay_minutes > 0`. The flag follows one rule exactly:

| delay_minutes | is_on_time | delivery_status |
|---|---|---|
| ≤ 5 | 1 | On Time |
| 6 – 15 | 0 | Slightly Delayed |
| > 15 | 0 | Significantly Delayed |

**Decision:** keep `is_on_time` as-is. The semantic layer documents "on time = delivered no more than 5 minutes after the promised time". The DQ suite checks the grace rule rather than a strict `delay ≤ 0`.

### 3.2 Stored ROAS is unrelated to revenue / spend ⚠️
On 99.5% of marketing rows `roas ≠ revenue_generated / spend`, and the correlation between them is **0.000**. The stored column is random (1.5–4.0) while the computed ratio ranges 0.41–9.68.

| | Stored `roas` (mean) | Computed revenue / spend |
|---|---|---|
| All campaigns | 2.74 | 1.97 |
| Rows with ROAS < 2 | 1,072 | 2,776 |

The question "which campaigns had ROAS below 2?" gives completely different answers depending on which one is used.

**Decision (proposed):** the metric ROAS is always `SUM(revenue_generated) / SUM(spend)`, the standard definition, and it re-aggregates correctly. Silver keeps the source value renamed `roas_reported` for lineage. Gold doesn't expose it to the agent. The DQ check logs this as a **warning** (known source issue), not a pipeline failure.

### 3.3 order_total does not equal price × quantity ⚠️
On 99.5% of orders `order_total` is not within 1% of `dim_product.price × quantity` (median ratio 2.4×, range 0.01× – 344×, correlation ≈ 0). The data is synthetic, so the order value was generated independently of the catalogue price.

**Decision (proposed):** `order_total` is the source of truth for GMV (it is the transaction amount; catalogue price can change after the sale). Don't derive or "fix" it. Logged as a DQ warning.

### 3.4 Damaged stock exceeds stock received on 39% of inventory rows ⚠️
`damaged_stock` is only ever 0 or 2. `stock_received` is 0, 1, 3 or 4. 28,411 rows have 0 received and 2 damaged. Over the whole period, damaged / received = 80,268 / 147,526 = **54%**.

Rejecting 39% of the table would wreck the inventory analysis, so these rows are not treated as invalid. Damage can plausibly happen to stock already on the shelf, not just to that day's delivery.

**Decision (proposed):** keep all rows. Add a Silver flag `damage_exceeds_received`. Define `damaged_stock_pct = SUM(damaged_stock) / SUM(stock_received)` at aggregate level only, documented as "damage relative to inbound volume". Logged as a DQ warning.

### 3.5 Registration date after first order date on 57% of customers
1,438 customers have `registration_date > first_order_date` (up to 595 days). 2,556 orders are dated before the customer registered. `first_order_date` itself is reliable: it exactly equals `MIN(order_date)` for every customer who has orders.

**Decision:** keep both dates, flag `registered_after_first_order` in Silver, and don't use registration_date for "new vs returning". New vs returning is derived from order history (first order in the period = new).

### 3.6 campaign_id is a row id, not a campaign
`campaign_id` is unique on every row (5,400 values). There are exactly 9 `campaign_name` values × 600 days = 5,400 rows.

**Decision:** in Gold, the campaign is identified by `campaign_name`. Keep `campaign_id` as a source row key (`campaign_row_id`). Fact grain = campaign_name × date. `channel` and `target_audience` vary by day within a campaign, so they stay on the fact, not on a campaign dimension.

### 3.7 Text values need standardising
- `city` has trailing whitespace on 6 rows (`'Khora '`). No case-only duplicates. 316 distinct cities, mostly tier-2/3 Indian cities.
- `day_part` and `delivery_time_band` use a Unicode en dash (`Morning (6–11)`, `11–15 min`) and `≤10 min`. LLM-generated SQL will tend to type a normal hyphen, so filters on the label would silently match nothing. **Decision:** Silver adds clean code columns (`day_part` = `Morning`, `delivery_time_band` = `11-15 min`) and keeps the original label as `*_label` for display.
- `day_part` buckets: Late Night 0–5, Morning 6–11, Afternoon 12–16, Evening 17–20, Night 21–23.

### 3.8 Pincodes are not all valid 6-digit codes
223 customers (9%) have pincodes of 3–5 digits (min 666). Indian pincodes are 6 digits. They look like leading zeros were lost on load, but no real pincode starts with 0, so padding would invent data. Pincodes are also not tied to cities (about 8 per city, random).

**Decision:** store pincode as a string, flag `pincode_valid`, and don't pad. Pincode isn't used in analysis.

### 3.9 Other observations
- **328 customers (13%) never ordered.** `first_order_date` is null for exactly these. Keep them in dim_customer: they matter for activation questions.
- **Segment doesn't match behaviour.** "Inactive" customers placed 1,190 orders, about as many as the other segments. Segment is a CRM label, not derived from activity. Answers about it should be described that way.
- **Products:** 51 product names across 268 SKUs ("Pet Treats" has 12 SKUs from different brands). 267 distinct brands (synthetic company names), so brand is almost a product key. 11 categories. `price ≤ mrp` everywhere. `margin_pct` takes 6 values (15–40%). `min_stock_level < max_stock_level` everywhere.
- **IDs need BIGINT.** order_id goes up to 9,998,297,778, which overflows a 32-bit int.
- **Delivery minutes** are 5–50 with promised 10–20 and distance 0.5–5 km, which is plausible for quick commerce.
- **The distribution is very flat.** On-time % by day part is 68.7–71.0%, and categories and payment methods are evenly split. The brief's example "why did on-time delivery drop in the evening?" has **no drop to find**: evening is 70.3% vs 69.4% overall. The agent must say so honestly rather than invent a cause. This is a good guardrail test for the eval set.

## 4. BI sort columns (`*_sort`)

`day_part_sort`, `delivery_status_sort` and `delivery_time_band_sort` exist for Power BI's "sort by column".

**Decision:** keep them in Gold (charts need correct ordering: Morning before Evening, ≤10 min before 30+ min). The semantic layer marks them as `sort_key_for: <column>` so the agent uses them only in `ORDER BY`, never as dimensions or metrics.

## 5. Rules this hands to Silver / Gold

| # | Rule | Layer | Severity |
|---|---|---|---|
| 1 | Trim and standardise text; add ASCII code columns for en-dash labels | Silver | fix |
| 2 | Cast IDs to BIGINT, dates to DATE, money to DECIMAL(12,2) | Silver | fix |
| 3 | Pincode → string + `pincode_valid` flag | Silver | flag |
| 4 | `registered_after_first_order` flag | Silver | flag |
| 5 | `damage_exceeds_received` flag; keep rows | Silver | flag |
| 6 | Rename source `roas` → `roas_reported`; compute ROAS from sums | Silver/Gold | warn |
| 7 | Quarantine to `rejects` only on hard failures: null/duplicate key, orphan FK, negative amount, unparseable date | Silver | reject |
| 8 | DQ asserts the on-time grace rule (≤ 5 min) | DQ | fail |
| 9 | "Last month" = last *complete* calendar month before max order date (Oct 2024); the Nov 2024 partial month is excluded by default | Semantic | rule |

There are currently zero rows that would hit rule 7. The rejects path will still be built and tested with deliberately bad rows in the incremental demo.
