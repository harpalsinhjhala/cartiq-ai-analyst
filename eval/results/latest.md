# Evaluation results

Date: 2026-12-23 | Model: `openai/gpt-oss-20b` | Questions run: 42 of 51

- **Answer accuracy: 97.6% (41/42)**
- **Guardrail pass rate: not run**
- Average latency: 11.5 s (includes waiting for the free-tier rate limit, excludes writing the insight)
- Average tokens per question: 2,863
- SQL self-corrections: 3

| Category | Passed | Accuracy |
|---|---|---|
| simple | 6/6 | 100% |
| filter | 6/6 | 100% |
| join | 7/7 | 100% |
| time | 5/5 | 100% |
| ranking | 6/6 | 100% |
| multi_step | 4/5 | 80% |
| follow_up | 4/4 | 100% |
| definition | 3/3 | 100% |

Not run (rate limit): def_04, adv_01, adv_02, adv_03, adv_04, adv_05, adv_06, adv_07, adv_08

## Failures

### multi_01: By how many percent did GMV change last month compared with the month before?

Reason: result differs from the expected rows

```sql
WITH gmv_month AS (
  SELECT
    DATE_TRUNC('MONTH', d.date) AS month_start,
    SUM(f.order_total) AS gmv
  FROM fact_orders AS f
  JOIN dim_date AS d
    ON f.order_date = d.date
  WHERE
    d.date BETWEEN CAST('2024-09-01' AS DATE) AND CAST('2024-10-31' AS DATE)
  GROUP BY
    DATE_TRUNC('MONTH', d.date)
)
SELECT
  month_start,
  gmv,
  ROUND(
    (
      gmv - LAG(gmv) OVER (ORDER BY month_start)
    ) / NULLIF(LAG(gmv) OVER (ORDER BY month_start), 0) * 100,
    2
  ) AS pct_change
FROM gmv_month
ORDER BY
  month_start
LIMIT 1000
```
