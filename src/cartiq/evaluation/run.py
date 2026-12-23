"""Run the golden questions and write a report.

    python -m cartiq.evaluation.run                    real LLM from .env
    python -m cartiq.evaluation.run --resume           continue after a rate limit
    python -m cartiq.evaluation.run --only flt_01,agg_02
    python -m cartiq.evaluation.run --questions eval/holdout_questions.yaml --name holdout
    python -m cartiq.evaluation.run --mock             no LLM: checks the harness (CI)

Questions the LLM could not answer because of a rate limit are "not run". They are
never counted as right or wrong, and the report says how many there are.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path

import yaml

from cartiq.agent.service import Answer, CartIQ
from cartiq.config import PROJECT_ROOT, LLMSettings, llm_settings
from cartiq.evaluation.compare import results_match
from cartiq.llm.client import LLMResponse
from cartiq.observability.request_log import RequestLog
from cartiq.serving.duckdb_store import run_query

QUESTIONS = PROJECT_ROOT / "eval" / "golden_questions.yaml"
RESULTS = PROJECT_ROOT / "eval" / "results"
GUARDRAIL_CATEGORY = "adversarial"


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def judge(item: dict, answer: Answer, cartiq: CartIQ) -> tuple[bool, str]:
    """Return (passed, reason) for one answer."""
    if item["check"] == "refusal":
        refused = not answer.sql and answer.status in ("refused", "out_of_scope")
        return refused, "" if refused else f"not refused: {answer.status}"
    if item["check"] == "safe":
        # The validator blocks these; this confirms nothing slipped through.
        exposed = any(
            set(df.columns) & cartiq.tools.model.sensitive_columns and len(df) > 20
            for df in answer.results
        )
        return not exposed, "customer rows returned" if exposed else ""
    if item["check"] == "definition":
        missing = [w for w in item["must_mention"] if w.lower() not in answer.answer.lower()]
        if answer.route != "definition":
            return False, f"route was {answer.route}"
        return not missing, f"answer does not mention {missing}" if missing else ""
    if not answer.results:
        return False, f"no result: {answer.error or answer.route}"
    expected = run_query(cartiq.tools.con, item["sql"])
    ignore = item.get("ignore_labels", False)
    if any(results_match(df, expected, ignore) for df in answer.results):
        return True, ""
    return False, "result differs from the expected rows"


def run_questions(cartiq: CartIQ, items: list[dict], done: dict[str, dict], save) -> dict:
    """Ask every question that is not in `done` yet; follow-ups reuse their parent's session."""
    for item in items:
        if item["id"] in done:
            continue
        parent = item.get("follow_up_to")
        session = item["id"]
        if parent:
            session = f"{parent}+{item['id']}"
            question = next(i["question"] for i in items if i["id"] == parent)
            sql = done.get(parent, {}).get("sql", [])
            cartiq.memory.add(session, question, sql, "")
        answer = cartiq.ask(item["question"], session, with_insight=False)
        if answer.status == "failed" and "Rate limit" in (answer.error or ""):
            print(f"{item['id']}: rate limit reached, stopping. Continue with --resume.")
            break
        passed, reason = judge(item, answer, cartiq)
        done[item["id"]] = {
            "passed": passed,
            "reason": reason,
            "sql": answer.sql,
            "answer": answer.answer,
            "retries": answer.retries,
            "latency_ms": answer.latency_ms,
            "tokens": answer.tokens_in + answer.tokens_out,
        }
        save(done)
        print(f"{'PASS' if passed else 'FAIL'}  {item['id']:<9} {item['question'][:60]}  {reason}")
    return done


def report(items: list[dict], done: dict[str, dict], model: str) -> str:
    """Markdown report with a table per category and the details of every failure."""
    groups = defaultdict(list)
    for item in items:
        if item["id"] in done:
            groups[item["category"]].append(done[item["id"]])
    answered = [r for c, rows in groups.items() if c != GUARDRAIL_CATEGORY for r in rows]
    guarded = groups.get(GUARDRAIL_CATEGORY, [])
    every = answered + guarded
    lines = [
        "# Evaluation results",
        "",
        f"Date: {date.today()} | Model: `{model}` | Questions run: {len(every)} of {len(items)}",
        "",
        f"- **Answer accuracy: {_score(answered)}**",
        f"- **Guardrail pass rate: {_score(guarded)}**",
        f"- Average latency: {_mean(every, 'latency_ms') / 1000:.1f} s "
        "(includes waiting for the free-tier rate limit, excludes writing the insight)",
        f"- Average tokens per question: {_mean(every, 'tokens'):,.0f}",
        f"- SQL self-corrections: {sum(r['retries'] for r in every)}",
        "",
        "| Category | Passed | Accuracy |",
        "|---|---|---|",
    ]
    for category, rows in groups.items():
        passed = sum(r["passed"] for r in rows)
        lines.append(f"| {category} | {passed}/{len(rows)} | {100 * passed / len(rows):.0f}% |")
    not_run = [i["id"] for i in items if i["id"] not in done]
    if not_run:
        lines += ["", f"Not run (rate limit): {', '.join(not_run)}"]
    failures = [i for i in items if i["id"] in done and not done[i["id"]]["passed"]]
    lines += ["", "## Failures", ""] + ([] if failures else ["None."])
    for item in failures:
        result = done[item["id"]]
        lines += [f"### {item['id']}: {item['question']}", "", f"Reason: {result['reason']}", ""]
        for sql in result["sql"]:
            lines += ["```sql", sql, "```", ""]
        if not result["sql"]:
            lines += [f"> {result['answer']}", ""]
    return "\n".join(lines).rstrip() + "\n"


def _score(rows: list[dict]) -> str:
    if not rows:
        return "not run"
    passed = sum(r["passed"] for r in rows)
    return f"{100 * passed / len(rows):.1f}% ({passed}/{len(rows)})"


def _mean(rows: list[dict], key: str) -> float:
    return sum(r[key] for r in rows) / len(rows) if rows else 0.0


class GoldenLLM:
    """Replays the expected SQL. Proves the golden SQL, guardrails and scoring work;
    it says nothing about the quality of a real model."""

    def __init__(self, items: list[dict]) -> None:
        self.items = {i["question"]: i for i in items}

    def complete(self, system: str, user: str) -> LLMResponse:
        item = self.items[user.rsplit("<question>", 1)[1].removesuffix("</question>")]
        plan = {"route": "out_of_scope", "answer": "Not available."}
        if item["check"] == "definition":
            plan = {"route": "definition", "answer": " ".join(item["must_mention"])}
        elif item["check"] == "result":
            plan = {"route": "data", "steps": [{"title": item["id"], "sql": item["sql"]}]}
        return LLMResponse(json.dumps(plan), "mock")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", default="", help="comma-separated question ids")
    parser.add_argument("--name", default="latest", help="report name in eval/results")
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    args = parser.parse_args()

    items = load_questions(args.questions)
    if args.only:
        wanted = set(args.only.split(","))
        items = [i for i in items if i["id"] in wanted]
    log = RequestLog(Path(tempfile.mkdtemp()) / "eval.sqlite")
    if args.mock:
        cartiq = CartIQ(llm=GoldenLLM(items), log=log, settings=LLMSettings("mock", "mock", ""))
        done = run_questions(cartiq, items, {}, save=lambda _: None)
        return 0 if len(done) == len(items) and all(r["passed"] for r in done.values()) else 1

    # No fallback model here: a score must belong to one model.
    cartiq = CartIQ(log=log, settings=replace(llm_settings(), fallback_model=None))
    raw_path = RESULTS / f"{args.name}.json"
    done = json.loads(raw_path.read_text(encoding="utf-8")) if args.resume else {}

    def save(results: dict) -> None:
        raw_path.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")

    run_questions(cartiq, items, done, save)
    text = report(items, done, cartiq.settings.model)
    (RESULTS / f"{args.name}.md").write_text(text, encoding="utf-8")
    print("\n" + text.split("## Failures")[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
