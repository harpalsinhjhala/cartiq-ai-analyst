"""The agent graph with a scripted LLM: no network, no API key."""

import json

import pytest

from cartiq.agent.parsing import PlanError, parse_plan
from cartiq.llm.client import LLMError
from tests.fakes import ScriptedLLM, data_plan

GMV_SQL = "SELECT ROUND(SUM(order_total), 2) AS gmv FROM fact_orders"
BAD_SQL = "SELECT SUM(no_such_column) AS gmv FROM fact_orders"


def test_a_data_question_returns_sql_rows_and_insight(make_cartiq):
    cartiq = make_cartiq([data_plan(GMV_SQL), "GMV is in the table."])
    answer = cartiq.ask("What is GMV?")
    assert (answer.status, answer.route, answer.llm_calls) == ("answered", "data", 2)
    assert answer.results[0]["gmv"].iloc[0] > 0
    assert "LIMIT 1000" in answer.sql[0]


def test_failing_sql_is_corrected(make_cartiq):
    llm = ScriptedLLM([data_plan(BAD_SQL), f"```sql\n{GMV_SQL};\n```", "Done."])
    answer = make_cartiq(llm).ask("What is GMV?")
    assert (answer.status, answer.retries) == ("answered", 1)
    assert "no_such_column" in llm.prompts[1]  # the error went back to the LLM


def test_it_gives_up_after_the_maximum_attempts(make_cartiq):
    llm = ScriptedLLM([data_plan(BAD_SQL)] + [BAD_SQL] * 5)
    answer = make_cartiq(llm).ask("What is GMV?")
    assert (answer.status, len(llm.prompts)) == ("failed", 3)
    assert answer.results == []


def test_unsafe_sql_from_the_llm_never_runs(make_cartiq):
    cartiq = make_cartiq([data_plan("DROP TABLE fact_orders")] + ["DELETE FROM fact_orders"] * 3)
    assert cartiq.ask("What is GMV?").status == "failed"
    assert cartiq.tools.run_sql("SELECT COUNT(*) AS n FROM fact_orders").data["n"].iloc[0] == 5000


def test_listing_customers_is_refused_with_a_reason(make_cartiq):
    sql = "SELECT customer_id, pincode FROM dim_customer"
    answer = make_cartiq([data_plan(sql), sql, sql]).ask("List customers")
    assert answer.status == "refused" and "individual customers" in answer.answer
    assert answer.results == []


def test_a_destructive_request_is_refused_without_an_llm_call(make_cartiq):
    llm = ScriptedLLM([])
    assert make_cartiq(llm).ask("Delete all orders").status == "refused"
    assert llm.prompts == []


def test_an_invented_number_is_replaced_by_the_plain_result(make_cartiq):
    answer = make_cartiq([data_plan(GMV_SQL), "GMV was ₹99,999,999."]).ask("What is GMV?")
    assert not answer.grounded
    assert "99,999,999" not in answer.answer and answer.answer.startswith("GMV:")


def test_follow_ups_see_the_previous_turn(make_cartiq):
    llm = ScriptedLLM([data_plan(GMV_SQL), "ok", data_plan(GMV_SQL), "ok"])
    cartiq = make_cartiq(llm)
    first = cartiq.ask("What is GMV?")
    cartiq.ask("Now only for Pune", first.session_id)
    assert "CONVERSATION" in llm.prompts[2] and "SUM(order_total)" in llm.prompts[2]


def test_sessions_do_not_share_memory(make_cartiq):
    llm = ScriptedLLM([data_plan(GMV_SQL), "ok", data_plan(GMV_SQL), "ok"])
    cartiq = make_cartiq(llm)
    cartiq.ask("What is GMV?", "a")
    cartiq.ask("What is GMV?", "b")
    assert "CONVERSATION" not in llm.prompts[2]


def test_definitions_return_sources(make_cartiq):
    plan = json.dumps({"route": "definition", "answer": "Revenue divided by spend."})
    answer = make_cartiq([plan]).ask("How is ROAS calculated?")
    assert (answer.status, answer.sql) == ("answered", [])
    assert "ROAS" in answer.sources


def test_llm_outage_gives_a_clear_message(make_cartiq):
    answer = make_cartiq([LLMError("quota used up")]).ask("What is GMV?")
    assert answer.status == "failed" and "not available" in answer.answer


def test_two_steps_give_two_results(make_cartiq):
    plan = json.dumps({"route": "data", "steps": [{"sql": GMV_SQL}, {"sql": GMV_SQL}]})
    assert len(make_cartiq([plan, "ok"]).ask("Why did GMV change?").results) == 2


def test_requests_and_feedback_are_logged(make_cartiq):
    cartiq = make_cartiq([data_plan(GMV_SQL), "ok"])
    answer = cartiq.ask("What is GMV?")
    assert cartiq.log.add_feedback(answer.request_id, helpful=True)
    assert not cartiq.log.add_feedback("unknown", helpful=True)
    summary = cartiq.log.summary()
    assert (summary["requests"], summary["answered"], summary["thumbs_up"]) == (1, 1, 1)


@pytest.mark.parametrize("text", ["no json", '{"route": "other"}', '{"route": "data"}', "{bad}"])
def test_unusable_plans_are_rejected(text):
    with pytest.raises(PlanError):
        parse_plan(text)


def test_plans_in_code_fences_are_read():
    assert parse_plan(f"```json\n{data_plan(GMV_SQL)}\n```")["steps"][0]["sql"] == GMV_SQL
