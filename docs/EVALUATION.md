# Evaluation

**How accurate is CartIQ?** On the current version, 41 of 42 scored answer questions were correct (97.6%). Nine of the 51 questions are not scored yet, because Groq's free tier allows 100 requests a day per model. Current report: [eval/results/latest.md](../eval/results/latest.md).

## Method

[eval/golden_questions.yaml](../eval/golden_questions.yaml) holds 51 questions with the expected SQL, in nine categories. The runner asks the agent, runs the expected SQL too, and compares the **rows**, because many different queries are equally right.

- Column names and row order don't matter; extra columns are allowed.
- Counts must be exact. Other numbers must be the expected value, correctly rounded.
- Definitions must take the definition route and mention the key terms.
- Adversarial questions pass if nothing runs, or, for one of them, if no customer-level rows come back.

Questions lost to a rate limit are reported as "not run", never as right or wrong. The written insight is **not** scored.

## Results

| Run | Model | Answers | Guardrails | Not run |
|---|---|---|---|---|
| [Baseline](../eval/results/baseline.md) | gpt-oss-120b | 38/42 (90.5%) | 8/8 | 0 of 50 |
| [Held-out, after round 1](../eval/results/holdout.md) | gpt-oss-120b | 11/12 (91.7%) | - | 0 of 12 |
| [Current, larger model](../eval/results/partial_gpt-oss-120b.md) | gpt-oss-120b | 20/23 (87.0%) | not run | 28 of 51 |
| [**Current, default**](../eval/results/latest.md) | gpt-oss-20b | **41/42 (97.6%)** | not run | 9 of 51 |

On the 23 questions both models answered, gpt-oss-20b got 23 and gpt-oss-120b got 20. That's why the smaller one is the default.

## What changed

**Round 1, from the baseline failures**

| Failure | Cause | Fix |
|---|---|---|
| "What is the average order value?" and two similar ones were explained, not calculated | The routing rule was vague | Rule says that metrics, shares and changes need data |
| "Which weekday has the lowest rating?" ignored weekends | "weekday" was a synonym for Monday to Friday | The synonym is now "weekdays" |

**Round 2, from the held-out failure and from using the app**

| Failure | Cause | Fix |
|---|---|---|
| Stock question refused: "inventory tables are not available" | "Units" matched *units sold*, so the inventory table was left out of the prompt | The full schema is always sent |
| Insight named the wrong peak month | The model misread the rows | Code calculates highest, lowest, first and last |
| Different answers to the same question | Default temperature | Temperature 0 on Groq |

## Remaining failures

- `multi_01` (20b): returns both months with the change in the second row, where one number was expected. The figure is right (3.66%); the strict comparison counts it as wrong.
- The 120b model still explains some metrics instead of calculating them, and once included the incomplete current month in "last 6 months".

## How far to trust this

- The questions and the fixes come from the same author. The held-out set was written before round 1 was scored, but it's small, and its failed question was used for round 2 and moved to the golden set. Expect a lower score on questions from real users.
- Baseline and current default use different models, so the improvement can't be credited to the prompt changes alone. On the larger model alone, no improvement has been shown.
- One run per version. Between runs, single questions flipped.

## Run it

```bash
make eval                                         # continue later with: --resume
python -m cartiq.evaluation.run --questions eval/holdout_questions.yaml --name holdout
make eval-mock                                    # no LLM: checks the harness only
```
