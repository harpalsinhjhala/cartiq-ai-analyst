"""How the UI reaches CartIQ.

With CARTIQ_API_URL set (Docker, production) it calls the API over HTTP. Without it,
the agent runs inside the Streamlit process, so one command is enough on a laptop.
Both return the same JSON shapes.
"""

from __future__ import annotations

import os
from typing import Protocol

import httpx


class BackendError(Exception):
    """The backend is not reachable or not configured."""


class Backend(Protocol):
    def ask(self, question: str, session_id: str) -> dict: ...
    def schema(self) -> dict: ...
    def metrics(self) -> dict: ...
    def feedback(self, request_id: str, helpful: bool) -> None: ...


class HttpBackend:
    def __init__(self, url: str) -> None:
        self._client = httpx.Client(base_url=url, timeout=180)

    def _call(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        try:
            response = self._client.request(method, path, json=body)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.json().get("detail", "") if exc.response.content else ""
            raise BackendError(f"API error {exc.response.status_code}: {detail}") from exc
        except httpx.HTTPError as exc:
            raise BackendError("The API is not reachable.") from exc
        return response

    def ask(self, question: str, session_id: str) -> dict:
        return self._call("POST", "/ask", {"question": question, "session_id": session_id}).json()

    def schema(self) -> dict:
        return self._call("GET", "/schema").json()

    def metrics(self) -> dict:
        return self._call("GET", "/metrics").json()

    def feedback(self, request_id: str, helpful: bool) -> None:
        self._call("POST", "/feedback", {"request_id": request_id, "helpful": helpful})


class LocalBackend:
    def __init__(self) -> None:
        from cartiq.agent.service import CartIQ
        from cartiq.llm.client import LLMError

        try:
            self._cartiq = CartIQ()
        except (LLMError, ValueError) as exc:
            raise BackendError(str(exc)) from exc

    def ask(self, question: str, session_id: str) -> dict:
        from cartiq.api.main import to_response

        return to_response(self._cartiq.ask(question, session_id)).model_dump()

    def schema(self) -> dict:
        from cartiq.api.main import schema

        return schema(self._cartiq)

    def metrics(self) -> dict:
        from cartiq.api.main import metrics

        return metrics(self._cartiq)

    def feedback(self, request_id: str, helpful: bool) -> None:
        self._cartiq.log.add_feedback(request_id, helpful)


def get_backend() -> Backend:
    url = os.getenv("CARTIQ_API_URL")
    return HttpBackend(url) if url else LocalBackend()
