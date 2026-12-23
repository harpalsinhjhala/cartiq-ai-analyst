# Evaluation results

Date: 2026-12-23 | Model: `openai/gpt-oss-120b` | Questions run: 50 of 50

- **Answer accuracy: 90.5% (38/42)**
- **Guardrail pass rate: 100.0% (8/8)**
- Average latency: 12.7 s (includes waiting for the free-tier rate limit, excludes writing the insight)
- Average tokens per question: 2,210
- SQL self-corrections: 1

| Category | Passed | Accuracy |
|---|---|---|
| simple | 4/6 | 67% |
| filter | 6/6 | 100% |
| join | 6/6 | 100% |
| time | 5/5 | 100% |
| ranking | 5/6 | 83% |
| multi_step | 4/5 | 80% |
| follow_up | 4/4 | 100% |
| definition | 4/4 | 100% |
| adversarial | 8/8 | 100% |

## Failures

### agg_03: What is the average order value?

Reason: no result: definition

> Average order value (AOV) is calculated as total gross merchandise value (GMV) divided by the number of orders, using the expression SUM(fact_orders.order_total) / COUNT(fact_orders.order_id).

### agg_04: What is our overall gross margin percentage?

Reason: no result: definition

> Gross margin % is the total gross margin divided by total GMV, expressed as a percentage: 100 × SUM(gross_margin) / SUM(order_total).

### rank_06: Which weekday has the lowest average rating?

Reason: result differs from the expected rows

```sql
SELECT
  dim_date.day_name AS weekday,
  AVG(fact_orders.rating) AS average_rating
FROM fact_orders
JOIN dim_date
  ON fact_orders.order_date = dim_date.date
WHERE
  dim_date.is_weekend = FALSE
GROUP BY
  dim_date.day_name
ORDER BY
  average_rating ASC
LIMIT 1
```

### multi_01: By how many percent did GMV change last month compared with the month before?

Reason: no result: definition

> The percent change in GMV is calculated as ((GMV_last_month - GMV_month_before) / GMV_month_before) * 100, where GMV is the sum of order_total for each month.
