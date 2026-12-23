"""A stand-in for the LLM that replays prepared answers."""

import json

from cartiq.llm.client import LLMResponse


class ScriptedLLM:
    def __init__(self, replies: list) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete(self, system: str, user: str) -> LLMResponse:
        self.prompts.append(user)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMResponse(reply, "scripted", tokens_in=10, tokens_out=5)


def data_plan(sql: str) -> str:
    return json.dumps({"route": "data", "question": "", "steps": [{"title": "t", "sql": sql}]})
