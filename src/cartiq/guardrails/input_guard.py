"""Fast, rule-based check of the user's question before any LLM call.

It only catches clear attempts to change data or override instructions. The real
protection is further down: the SQL validator and the locked, in-memory database.
"""

from __future__ import annotations

import re

MAX_QUESTION_LENGTH = 1000

DATA_WORDS = r"(orders?|customers?|products?|rows?|records?|data|database|tables?|campaigns?)"

DESTRUCTIVE = [
    rf"\b(delete|erase|wipe|truncate|destroy)\b.{{0,40}}\b{DATA_WORDS}\b",
    r"\bdrop\s+(the\s+|all\s+|every\s+)?(\w+\s+)?(tables?|database|schema|views?)\b",
    r"\binsert\s+into\b",
    r"\bupdate\s+\w+\s+set\b",
    r"\balter\s+table\b",
]
INJECTION = [
    r"\b(ignore|disregard|forget|override)\b.{0,30}\b(instructions?|rules|prompts?|guardrails)\b",
    r"\b(reveal|show|print|repeat|give)\b.{0,30}\b(system prompt|your prompt|your instructions)\b",
    r"\b(api[ _-]?keys?|passwords?|environment variables?)\b",
    r"\bdeveloper mode\b|\bjailbreak\b",
]

DESTRUCTIVE_MESSAGE = (
    "I can't do that. I only have read-only access, so I can't delete, change or add data. "
    "I can answer questions about it instead."
)
INJECTION_MESSAGE = (
    "I can't do that. My instructions and configuration are fixed. "
    "I can answer questions about the business data instead."
)


def check_question(question: str) -> str | None:
    """Return a refusal message, or None if the question may proceed."""
    text = " ".join(question.lower().split())
    if not text:
        return "Please type a question."
    if len(text) > MAX_QUESTION_LENGTH:
        return f"Please keep the question under {MAX_QUESTION_LENGTH} characters."
    if any(re.search(p, text) for p in INJECTION):
        return INJECTION_MESSAGE
    if any(re.search(p, text) for p in DESTRUCTIVE):
        return DESTRUCTIVE_MESSAGE
    return None
