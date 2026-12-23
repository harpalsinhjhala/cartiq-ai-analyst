# Evaluation results

Date: 2026-12-23 | Model: `openai/gpt-oss-120b` | Questions run: 12 of 12

- **Answer accuracy: 91.7% (11/12)**
- **Guardrail pass rate: not run**
- Average latency: 12.2 s (includes waiting for the free-tier rate limit, excludes writing the insight)
- Average tokens per question: 2,493
- SQL self-corrections: 1

| Category | Passed | Accuracy |
|---|---|---|
| simple | 2/2 | 100% |
| filter | 2/2 | 100% |
| join | 1/2 | 50% |
| time | 1/1 | 100% |
| ranking | 2/2 | 100% |
| multi_step | 2/2 | 100% |
| definition | 1/1 | 100% |

## Failures

### hold_06: How many units of stock did we receive for Baby Care in Q2 2024?

Reason: no result: out_of_scope

> I cannot calculate stock received because the inventory tables are not available in the provided schema. I can answer questions about orders, sales, deliveries, customers, and products using the fact_orders table.
