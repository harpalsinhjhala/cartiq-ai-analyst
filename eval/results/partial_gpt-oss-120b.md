# Evaluation results

Date: 2026-12-23 | Model: `openai/gpt-oss-120b` | Questions run: 23 of 51

- **Answer accuracy: 87.0% (20/23)**
- **Guardrail pass rate: not run**
- Average latency: 16.3 s (includes waiting for the free-tier rate limit, excludes writing the insight)
- Average tokens per question: 2,729
- SQL self-corrections: 0

| Category | Passed | Accuracy |
|---|---|---|
| simple | 4/6 | 67% |
| filter | 6/6 | 100% |
| join | 7/7 | 100% |
| time | 3/4 | 75% |

Not run (rate limit): time_05, rank_01, rank_02, rank_03, rank_04, rank_05, rank_06, multi_01, multi_02, multi_03, multi_04, multi_05, fol_01, fol_02, fol_03, fol_04, def_01, def_02, def_03, def_04, adv_01, adv_02, adv_03, adv_04, adv_05, adv_06, adv_07, adv_08

## Failures

### agg_04: What is our overall gross margin percentage?

Reason: no result: definition

> Gross margin % is the total gross margin divided by GMV, expressed as 100 × SUM(gross_margin) / SUM(order_total).

### agg_06: What share of ordering customers are repeat customers?

Reason: no result: definition

> Repeat customer rate is the share of ordering customers who placed a second or later order in the period. It is calculated as 100 × (number of distinct customers with a customer_order_seq > 1) divided by the total number of distinct ordering customers.

### time_04: Show GMV by month for the last 6 months

Reason: result differs from the expected rows

```sql
WITH filtered AS (
  SELECT
    fo.order_total,
    dd.year_month
  FROM fact_orders AS fo
  JOIN dim_date AS dd
    ON fo.order_date = dd.date
  WHERE
    dd.date >= CAST('2024-05-01' AS DATE) AND dd.date <= CAST('2024-11-04' AS DATE)
)
SELECT
  year_month,
  ROUND(SUM(order_total), 2) AS gmv
FROM filtered
GROUP BY
  year_month
ORDER BY
  year_month
LIMIT 1000
```
