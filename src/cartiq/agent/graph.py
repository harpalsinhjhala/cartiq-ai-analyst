"""The agent as a LangGraph state machine.

    guard ──blocked──────────────────────────────► END
      │
    retrieve ► plan ──definition / out of scope──► END
                │ data
                ▼
           ┌► run_step ──error──► fix_sql ─┐
           │    │  ▲                       │
           │    │  └───────────────────────┘   (at most MAX_SQL_ATTEMPTS per step)
           └────┘ next step
                │ all steps done
                ▼
              chart ► insight ► END

Each node is a small method that reads the shared state and returns what it changed.
Two LLM calls answer a normal question (plan, insight); each SQL correction adds one.
"""

from __future__ import annotations

from typing import Any, TypedDict

import duckdb
import pandas as pd
from langgraph.graph import END, START, StateGraph

from cartiq.agent import prompts
from cartiq.agent.grounding import key_facts, plain_summary, tidy_numbers, ungrounded_numbers
from cartiq.agent.parsing import PlanError, parse_plan, strip_sql
from cartiq.config import MAX_SQL_ATTEMPTS
from cartiq.guardrails.input_guard import check_question
from cartiq.guardrails.sql_validator import PersonalDataError, SQLValidationError
from cartiq.llm.client import LLMClient, LLMError, LLMResponse
from cartiq.serving.duckdb_store import QueryTimeoutError
from cartiq.tools.toolbox import SemanticContext, Toolbox

MAX_ROWS_IN_PROMPT = 30
FAILED_MESSAGE = (
    "I could not build a working query for this question. Try rephrasing it, for example "
    "by naming the metric and the period."
)
PRIVACY_MESSAGE = (
    "I can't list individual customers. I can count or compare them, for example "
    "by city or segment."
)
LLM_DOWN_MESSAGE = "The language model is not available right now. Please try again later."


class AgentState(TypedDict, total=False):
    # input
    question: str
    history: list[dict]
    with_insight: bool
    # working state
    context: SemanticContext
    docs: list
    steps: list[dict]
    step_index: int
    attempts: int
    error: str | None
    results: list[pd.DataFrame]
    executed_sql: list[str]
    chart_type: str
    llm_calls: list[LLMResponse]
    # output
    status: str  # answered | refused | out_of_scope | failed
    route: str
    standalone_question: str
    answer: str
    charts: list[dict]
    sources: list[str]
    retries: int
    grounded: bool


class AgentGraph:
    def __init__(self, tools: Toolbox, llm: LLMClient) -> None:
        self.tools = tools
        self.llm = llm
        self.app = self._build()

    def _build(self):
        graph = StateGraph(AgentState)
        for name in ("guard", "retrieve", "plan", "run_step", "fix_sql", "chart", "insight"):
            graph.add_node(name, getattr(self, name))
        graph.add_edge(START, "guard")
        graph.add_conditional_edges("guard", _unless_finished("retrieve"), ["retrieve", END])
        graph.add_edge("retrieve", "plan")
        graph.add_conditional_edges("plan", _unless_finished("run_step"), ["run_step", END])
        graph.add_conditional_edges("run_step", _after_step, ["run_step", "fix_sql", "chart", END])
        graph.add_conditional_edges("fix_sql", _unless_finished("run_step"), ["run_step", END])
        graph.add_edge("chart", "insight")
        graph.add_edge("insight", END)
        return graph.compile()

    def run(self, question: str, history: list[dict] | None = None, with_insight: bool = True):
        state: AgentState = {
            "question": question.strip(),
            "history": history or [],
            "with_insight": with_insight,
            "llm_calls": [],
            "results": [],
            "executed_sql": [],
            "charts": [],
            "sources": [],
            "retries": 0,
            "grounded": True,
        }
        return self.app.invoke(state)

    # --- nodes -------------------------------------------------------------

    def guard(self, state: AgentState) -> dict[str, Any]:
        refusal = check_question(state["question"])
        if refusal:
            return {"status": "refused", "route": "refused", "answer": refusal}
        return {}

    def retrieve(self, state: AgentState) -> dict[str, Any]:
        """Find the relevant metrics and glossary sections."""
        # A follow-up like "now for Pune" only makes sense with the question before it.
        query = " ".join([t["question"] for t in state["history"][-1:]] + [state["question"]])
        return {
            "context": self.tools.search_semantic_layer(query),
            "docs": self.tools.search_docs(state["question"]),
        }

    def plan(self, state: AgentState) -> dict[str, Any]:
        """One LLM call: resolve the follow-up, choose the route, write the SQL."""
        context = state["context"]
        user = prompts.plan_user(
            question=state["question"],
            history=_format_history(state["history"]),
            schema=self.tools.get_schema(),
            metrics="\n".join(m.to_prompt() for m in context.metrics),
            filters="\n".join(f"- {p}: {sql}" for p, sql in context.filters.items()),
            rules=self.tools.rules,
            docs="\n".join(f"[{d.title}] {d.text}" for d in state["docs"]),
        )
        system = prompts.plan_system(self.tools.model)
        calls = list(state["llm_calls"])
        plan = None
        for _ in range(2):  # one more try if the reply is not valid JSON
            try:
                reply = self.llm.complete(system, user)
            except LLMError as exc:
                return _failed(LLM_DOWN_MESSAGE, str(exc), calls)
            calls.append(reply)
            try:
                plan = parse_plan(reply.text)
                break
            except PlanError as exc:
                error = str(exc)
        if plan is None:
            return _failed(FAILED_MESSAGE, error, calls)

        update = {
            "route": plan["route"],
            "standalone_question": plan["question"] or state["question"],
            "llm_calls": calls,
        }
        if plan["route"] == "data":
            return update | {
                "steps": plan["steps"],
                "step_index": 0,
                "attempts": 0,
                "chart_type": plan["chart"],
            }
        status = "answered" if plan["route"] == "definition" else "out_of_scope"
        sources = [d.title for d in state["docs"]] if plan["route"] == "definition" else []
        answer = plan["answer"] or "I can't answer that from the available data."
        return update | {"status": status, "answer": answer, "sources": sources}

    def run_step(self, state: AgentState) -> dict[str, Any]:
        """Validate and execute the SQL of the current step."""
        step = state["steps"][state["step_index"]]
        attempts = state["attempts"] + 1
        try:
            result = self.tools.run_sql(step["sql"])
        except (SQLValidationError, QueryTimeoutError, duckdb.Error) as exc:
            error = str(exc)[:500]
            if attempts >= MAX_SQL_ATTEMPTS:
                if isinstance(exc, PersonalDataError):
                    return {"status": "refused", "answer": PRIVACY_MESSAGE, "error": error}
                return _failed(FAILED_MESSAGE, error, state["llm_calls"])
            return {"error": error, "attempts": attempts}
        return {
            "error": None,
            "attempts": 0,
            "step_index": state["step_index"] + 1,
            "results": [*state["results"], result.data],
            "executed_sql": [*state["executed_sql"], result.sql],
        }

    def fix_sql(self, state: AgentState) -> dict[str, Any]:
        """Send the error back to the LLM and replace the failing query."""
        index = state["step_index"]
        step = state["steps"][index]
        user = prompts.fix_user(
            state["standalone_question"],
            self.tools.get_schema(),
            step["sql"],
            state["error"] or "",
        )
        try:
            reply = self.llm.complete(prompts.FIX_SYSTEM, user)
        except LLMError as exc:
            return _failed(LLM_DOWN_MESSAGE, str(exc), state["llm_calls"])
        steps = list(state["steps"])
        steps[index] = {**step, "sql": strip_sql(reply.text)}
        return {
            "steps": steps,
            "retries": state["retries"] + 1,
            "llm_calls": [*state["llm_calls"], reply],
        }

    def chart(self, state: AgentState) -> dict[str, Any]:
        charts = [
            self.tools.make_chart(df, state["chart_type"], step["title"])
            for df, step in zip(state["results"], state["steps"], strict=True)
        ]
        return {"charts": [c for c in charts if c]}

    def insight(self, state: AgentState) -> dict[str, Any]:
        """Write 2-3 sentences, then check every number against the results."""
        results = state["results"]
        fallback = {"status": "answered", "answer": plain_summary(results)}
        if not state["with_insight"] or all(df.empty for df in results):
            return fallback
        tables = "\n\n".join(
            f"{step['title']} ({len(df)} rows)\n"
            f"{df.head(MAX_ROWS_IN_PROMPT).round(2).to_csv(index=False)}"
            f"KEY FACTS\n{key_facts(df)}"
            for df, step in zip(results, state["steps"], strict=True)
        )
        try:
            reply = self.llm.complete(
                prompts.insight_system(self.tools.model),
                prompts.insight_user(state["standalone_question"], tables),
            )
        except LLMError as exc:
            return fallback | {"error": str(exc)}  # the data is still a valid answer
        update = {"llm_calls": [*state["llm_calls"], reply]}
        text = tidy_numbers(reply.text.strip())
        invented = ungrounded_numbers(text, state["standalone_question"], results)
        if not text or invented:
            return fallback | update | {"grounded": False}
        return update | {"status": "answered", "answer": text}


# --- routing ---------------------------------------------------------------


def _unless_finished(next_node: str):
    """Go to `next_node`, or stop if a node already set the final status."""
    return lambda state: END if state.get("status") else next_node


def _after_step(state: AgentState) -> str:
    if state.get("status"):
        return END
    if state.get("error"):
        return "fix_sql"
    return "run_step" if state["step_index"] < len(state["steps"]) else "chart"


def _failed(message: str, error: str, calls: list[LLMResponse]) -> dict[str, Any]:
    return {"status": "failed", "answer": message, "error": error, "llm_calls": calls}


def _format_history(history: list[dict]) -> str:
    return "\n".join(
        f"User: {t['question']}\nSQL: {' ; '.join(' '.join(s.split()) for s in t['sql'])}"
        if t["sql"]
        else f"User: {t['question']}\nAnswer: {t['answer'][:300]}"
        for t in history
    )
