# Semantic layer

The language model doesn't know what "last month" or "ROAS" means here. The [semantic/](../semantic/) folder tells it. It is the only place with business knowledge: prompts and agent code contain none.

| File | Contents |
|---|---|
| `tables.yaml` | Tables, columns, allowed values, join paths. Also the **allow-list**: a table that isn't here can't be queried |
| `metrics.yaml` | 23 metrics with their exact SQL |
| `synonyms.yaml` | What people say ("sales", "CAC") → metric or filter |
| `rules.yaml` | Domain name, example questions, business rules, relative dates |

[docs/business_glossary.md](business_glossary.md) holds the longer explanations for "what does X mean" questions.

## How a question uses it

1. Whole-word synonym matches select metrics, for example "sales" → `gmv`.
2. Vector search adds up to four metrics that are close in meaning.
3. All six tables go into the prompt. An earlier version sent only the tables the matched metrics needed; it failed when a synonym matched the wrong metric (see [EVALUATION.md](EVALUATION.md)).
4. Business rules are added with real dates filled in.

## Rules worth knowing

- **"Last month" is October 2024.** The data ends on 4 November 2024, so relative dates count from there, and November has only four days.
- **Ratios are ratios of sums**, never averages of ratios.
- **Sensitive columns** (`customer_id`, `pincode`) may be counted. Listing them is limited to rankings of 20 rows.
- **Hidden columns** exist in the data but aren't shown to the model.

## Tests that keep it honest

[tests/test_semantic.py](../tests/test_semantic.py) compares the YAML with the real tables: every column exists, every list of allowed values matches the data, every metric and filter runs.

## Using another domain

1. Put your tables as Parquet files in `data/gold_snapshot/`.
2. Rewrite the four YAML files and the glossary.
3. Replace `eval/golden_questions.yaml` and run the evaluation.

No Python change is needed for the app. The pipeline in `src/cartiq/pipeline` is specific to this dataset. This path has not been tried with a second dataset yet.
