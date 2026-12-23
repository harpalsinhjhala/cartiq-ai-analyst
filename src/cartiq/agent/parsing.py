"""Read LLM replies: a JSON plan, or a bare SQL query."""

from __future__ import annotations

import json
import re

ROUTES = ("data", "definition", "out_of_scope")
MAX_STEPS = 3


class PlanError(Exception):
    """The reply is not a usable plan."""


def parse_plan(text: str) -> dict:
    """Extract and check the JSON plan. Tolerates code fences and text around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise PlanError("The reply contains no JSON object.")
    try:
        plan = json.loads(text[start : end + 1], strict=False)
    except json.JSONDecodeError as exc:
        raise PlanError(f"The reply is not valid JSON: {exc}") from exc
    route = plan.get("route")
    if route not in ROUTES:
        raise PlanError(f"Unknown route {route!r}.")
    steps = [
        {"title": str(s.get("title", "")), "sql": strip_sql(s["sql"])}
        for s in plan.get("steps") or []
        if isinstance(s, dict) and s.get("sql")
    ][:MAX_STEPS]
    if route == "data" and not steps:
        raise PlanError("A data question needs at least one SQL step.")
    return {
        "route": route,
        "question": str(plan.get("question") or ""),
        "steps": steps if route == "data" else [],
        "chart": plan.get("chart") or "auto",
        "answer": str(plan.get("answer") or ""),
    }


def strip_sql(text: str) -> str:
    """Remove code fences and a trailing semicolon."""
    fenced = re.search(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return (fenced.group(1) if fenced else text).strip().rstrip(";").strip()
