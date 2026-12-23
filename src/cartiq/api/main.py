"""FastAPI backend.

uvicorn cartiq.api.main:app --port 8000      docs at http://localhost:8000/docs
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from cartiq.agent.service import Answer, CartIQ
from cartiq.llm.client import LLMError


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(None, max_length=64, description="Repeat it for follow-ups")


class TableResult(BaseModel):
    columns: list[str]
    rows: list[list]


class AskResponse(BaseModel):
    request_id: str
    session_id: str
    status: str = Field(description="answered, refused, out_of_scope or failed")
    route: str
    answer: str
    sql: list[str]
    tables: list[TableResult]
    charts: list[dict]
    sources: list[str]
    retries: int
    latency_ms: int


class FeedbackRequest(BaseModel):
    request_id: str
    helpful: bool
    comment: str = Field("", max_length=1000)


def table_result(df: pd.DataFrame) -> TableResult:
    """DataFrame to JSON-safe rows (dates as text, NaN as null)."""
    raw = json.loads(df.to_json(orient="split", date_format="iso", index=False))
    return TableResult(columns=[str(c) for c in raw["columns"]], rows=raw["data"])


def to_response(answer: Answer) -> AskResponse:
    shared = set(AskResponse.model_fields) - {"tables"}
    return AskResponse(
        **{name: getattr(answer, name) for name in shared},
        tables=[table_result(df) for df in answer.results],
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load the database, the index and the LLM client once, at startup."""
    try:
        app.state.cartiq = CartIQ()
    except (LLMError, ValueError) as exc:
        # Start anyway, so /health can say what is wrong.
        app.state.cartiq, app.state.startup_error = None, str(exc)
    yield


app = FastAPI(title="CartIQ", description="AI analytics assistant", lifespan=lifespan)


def get_cartiq(request: Request) -> CartIQ:
    if request.app.state.cartiq is None:
        raise HTTPException(503, request.app.state.startup_error)
    return request.app.state.cartiq


Service = Annotated[CartIQ, Depends(get_cartiq)]


@app.get("/health")
def health(request: Request) -> dict:
    cartiq = getattr(request.app.state, "cartiq", None)
    if cartiq is None:
        return {"status": "not_configured", "detail": request.app.state.startup_error}
    return {"status": "ok", "provider": cartiq.settings.provider, "model": cartiq.settings.model}


@app.post("/ask")
def ask(body: AskRequest, cartiq: Service) -> AskResponse:
    return to_response(cartiq.ask(body.question, body.session_id))


@app.get("/schema")
def schema(cartiq: Service) -> dict:
    """Domain, tables and columns the assistant knows."""
    model = cartiq.tools.model
    tables = [
        {
            "name": t.name,
            "description": t.description,
            "grain": t.grain,
            "columns": [
                {"name": c.name, "type": c.type, "description": c.description}
                for c in t.columns
                if not c.hidden
            ],
        }
        for t in model.tables.values()
    ]
    return {"domain": model.domain, "tables": tables}


@app.get("/metrics")
def metrics(cartiq: Service) -> dict:
    """Metric definitions, and usage figures from the request log."""
    definitions = [
        {"name": m.name, "description": m.description, "sql": m.sql, "unit": m.unit}
        for m in cartiq.tools.model.metrics.values()
    ]
    return {"definitions": definitions, "usage": cartiq.log.summary()}


@app.post("/feedback", status_code=204)
def feedback(body: FeedbackRequest, cartiq: Service) -> None:
    if not cartiq.log.add_feedback(body.request_id, body.helpful, body.comment):
        raise HTTPException(404, "Unknown request_id")
