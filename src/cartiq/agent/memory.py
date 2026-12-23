"""Conversation memory: the last few turns of each session, kept in process memory."""

from __future__ import annotations

import threading
from collections import OrderedDict, deque

MAX_TURNS = 3
MAX_SESSIONS = 500


class ConversationMemory:
    def __init__(self) -> None:
        self._sessions: OrderedDict[str, deque] = OrderedDict()
        self._lock = threading.Lock()

    def history(self, session_id: str) -> list[dict]:
        with self._lock:
            return list(self._sessions.get(session_id, ()))

    def add(self, session_id: str, question: str, sql: list[str], answer: str) -> None:
        with self._lock:
            turns = self._sessions.setdefault(session_id, deque(maxlen=MAX_TURNS))
            turns.append({"question": question, "sql": sql, "answer": answer})
            self._sessions.move_to_end(session_id)
            while len(self._sessions) > MAX_SESSIONS:
                self._sessions.popitem(last=False)
