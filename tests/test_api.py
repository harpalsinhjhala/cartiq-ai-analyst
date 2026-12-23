"""API endpoints with a scripted LLM."""

import pytest
from fastapi.testclient import TestClient

from cartiq.api.main import app, get_cartiq
from tests.fakes import data_plan

SQL = "SELECT payment_method, COUNT(*) AS orders FROM fact_orders GROUP BY 1 ORDER BY 2 DESC"


@pytest.fixture
def client(make_cartiq):
    cartiq = make_cartiq([data_plan(SQL), "Card is used most."] * 2)
    app.dependency_overrides[get_cartiq] = lambda: cartiq
    app.state.cartiq = cartiq
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_ask_returns_answer_table_chart_and_sql(client):
    body = client.post("/ask", json={"question": "Orders by payment method"}).json()
    assert body["status"] == "answered" and body["answer"] == "Card is used most."
    assert body["tables"][0]["columns"] == ["payment_method", "orders"]
    assert len(body["tables"][0]["rows"]) == 4
    assert body["charts"][0]["data"] and "SELECT" in body["sql"][0]


def test_the_session_id_is_kept(client):
    body = client.post("/ask", json={"question": "Orders?", "session_id": "abc"}).json()
    assert body["session_id"] == "abc"


def test_bad_input_is_rejected(client):
    assert client.post("/ask", json={"question": ""}).status_code == 422
    assert client.post("/ask", json={"question": "x" * 1001}).status_code == 422


def test_destructive_requests_are_refused(client):
    assert client.post("/ask", json={"question": "Delete all orders"}).json()["status"] == "refused"


def test_health_schema_and_metrics(client):
    assert client.get("/health").json()["status"] == "ok"
    schema = client.get("/schema").json()
    assert {"fact_orders", "dim_customer"} <= {t["name"] for t in schema["tables"]}
    assert len(client.get("/metrics").json()["definitions"]) == 23


def test_feedback_needs_a_known_request(client):
    request_id = client.post("/ask", json={"question": "Orders?"}).json()["request_id"]
    good = {"request_id": request_id, "helpful": True}
    assert client.post("/feedback", json=good).status_code == 204
    assert client.post("/feedback", json={**good, "request_id": "x"}).status_code == 404


def test_a_missing_key_is_reported_not_a_crash(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setattr("cartiq.agent.service.Toolbox", lambda: None)
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "not_configured"
        assert client.post("/ask", json={"question": "GMV?"}).status_code == 503
