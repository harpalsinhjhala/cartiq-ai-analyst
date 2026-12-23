"""CartIQ's front door: ask(question) runs the graph, keeps memory and writes the log.

The API, the Streamlit app and the evaluation all use this one class.

    python -m cartiq.agent.service "What was GMV last month?"
"""

from __future__ import annotations

import sys
import time
import uuid
from dataclasses import dataclass, field

import pandas as pd

from cartiq.agent.graph import AgentGraph
from cartiq.agent.memory import ConversationMemory
from cartiq.config import LLMSettings, llm_settings
from cartiq.llm.client import LLMClient, get_client
from cartiq.observability.request_log import RequestLog
from cartiq.tools.toolbox import Toolbox


@dataclass
class Answer:
    request_id: str
    session_id: str
    question: str
    status: str
    route: str
    answer: str
    sql: list[str] = field(default_factory=list)
    results: list[pd.DataFrame] = field(default_factory=list)
    charts: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    retries: int = 0
    grounded: bool = True
    latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    llm_calls: int = 0
    error: str | None = None


class CartIQ:
    def __init__(
        self,
        tools: Toolbox | None = None,
        llm: LLMClient | None = None,
        log: RequestLog | None = None,
        settings: LLMSettings | None = None,
    ) -> None:
        self.settings = settings or llm_settings()
        self.tools = tools or Toolbox()
        self.graph = AgentGraph(self.tools, llm or get_client(self.settings))
        self.memory = ConversationMemory()
        self.log = log or RequestLog()

    def ask(
        self, question: str, session_id: str | None = None, with_insight: bool = True
    ) -> Answer:
        session_id = session_id or uuid.uuid4().hex
        started = time.perf_counter()
        state = self.graph.run(question, self.memory.history(session_id), with_insight)
        latency_ms = round((time.perf_counter() - started) * 1000)
        calls = state["llm_calls"]
        answer = Answer(
            request_id=uuid.uuid4().hex,
            session_id=session_id,
            question=question,
            status=state["status"],
            route=state.get("route", "unknown"),
            answer=state["answer"],
            sql=state["executed_sql"],
            results=state["results"],
            charts=state["charts"],
            sources=state["sources"],
            retries=state["retries"],
            grounded=state["grounded"],
            latency_ms=latency_ms,
            tokens_in=sum(c.tokens_in for c in calls),
            tokens_out=sum(c.tokens_out for c in calls),
            llm_calls=len(calls),
            error=state.get("error"),
        )
        if answer.status == "answered":
            standalone = state.get("standalone_question", question)
            self.memory.add(session_id, standalone, answer.sql, answer.answer)
        self._write_log(answer, calls[-1].model if calls else "")
        return answer

    def _write_log(self, answer: Answer, model: str) -> None:
        cost = answer.tokens_in * self.settings.price_in + answer.tokens_out * (
            self.settings.price_out
        )
        self.log.record(
            {
                "request_id": answer.request_id,
                "session_id": answer.session_id,
                "question": answer.question,
                "route": answer.route,
                "status": answer.status,
                "sql": answer.sql,
                "error": answer.error,
                "retries": answer.retries,
                "grounded": int(answer.grounded),
                "latency_ms": answer.latency_ms,
                "llm_calls": answer.llm_calls,
                "tokens_in": answer.tokens_in,
                "tokens_out": answer.tokens_out,
                "cost_usd": cost / 1_000_000,
                "model": model,
            }
        )


def main() -> None:
    cartiq = CartIQ()
    session = uuid.uuid4().hex
    for question in sys.argv[1:]:
        answer = cartiq.ask(question, session)
        print(f"\nQ: {question}\n[{answer.status}, {answer.latency_ms / 1000:.1f}s]")
        print(answer.answer)
        for sql, df in zip(answer.sql, answer.results, strict=True):
            print(f"\n{sql}\n{df.head(10).to_string(index=False)}")
        if answer.error:
            print(f"Error: {answer.error}")


if __name__ == "__main__":
    main()
