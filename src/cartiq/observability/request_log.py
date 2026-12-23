"""Request log in SQLite: what was asked, what ran, how it went, what it cost."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from cartiq.config import REQUEST_LOG_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY, created_at TEXT, session_id TEXT, question TEXT,
    route TEXT, status TEXT, sql TEXT, error TEXT, retries INTEGER, grounded INTEGER,
    latency_ms INTEGER, llm_calls INTEGER, tokens_in INTEGER, tokens_out INTEGER,
    cost_usd REAL, model TEXT
);
CREATE TABLE IF NOT EXISTS feedback (
    request_id TEXT PRIMARY KEY, created_at TEXT, helpful INTEGER, comment TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RequestLog:
    def __init__(self, path: Path = REQUEST_LOG_PATH) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as con, con:
            con.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def record(self, entry: dict) -> None:
        row = {**entry, "created_at": _now(), "sql": json.dumps(entry["sql"])}
        columns = ", ".join(row)
        marks = ", ".join(f":{c}" for c in row)
        with closing(self._connect()) as con, con:
            con.execute(f"INSERT INTO requests ({columns}) VALUES ({marks})", row)

    def add_feedback(self, request_id: str, helpful: bool, comment: str = "") -> bool:
        """Store a thumbs up/down. Returns False if the request does not exist."""
        with closing(self._connect()) as con, con:
            known = con.execute("SELECT 1 FROM requests WHERE request_id = ?", [request_id])
            if known.fetchone() is None:
                return False
            con.execute(
                "INSERT OR REPLACE INTO feedback VALUES (?, ?, ?, ?)",
                [request_id, _now(), int(helpful), comment],
            )
        return True

    def summary(self) -> dict:
        with closing(self._connect()) as con:
            usage = con.execute(
                "SELECT COUNT(*) AS requests, SUM(status = 'answered') AS answered, "
                "SUM(status = 'failed') AS failed, SUM(status = 'refused') AS refused, "
                "ROUND(AVG(latency_ms)) AS avg_latency_ms, SUM(retries) AS sql_retries, "
                "SUM(tokens_in) AS tokens_in, SUM(tokens_out) AS tokens_out, "
                "ROUND(SUM(cost_usd), 4) AS cost_usd FROM requests"
            ).fetchone()
            votes = con.execute(
                "SELECT COALESCE(SUM(helpful), 0) AS thumbs_up, "
                "COALESCE(SUM(1 - helpful), 0) AS thumbs_down FROM feedback"
            ).fetchone()
        return {k: v or 0 for k, v in {**dict(usage), **dict(votes)}.items()}
