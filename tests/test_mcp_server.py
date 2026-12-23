"""MCP tools, called through a real MCP client session in memory."""

import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from cartiq.mcp_server.server import server


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def call(tool: str, **arguments) -> str:
    async with create_connected_server_and_client_session(server._mcp_server) as client:
        result = await client.call_tool(tool, arguments)
        return result.content[0].text


@pytest.mark.anyio
async def test_tools_answer():
    assert "fact_orders" in await call("list_tables")
    assert "delay_minutes" in await call("describe_table", table="fact_orders")
    assert "SUM(fact_marketing.spend)" in await call("get_metric", name="ROAS")
    result = json.loads(await call("run_readonly_sql", sql="SELECT COUNT(*) AS n FROM fact_orders"))
    assert result["rows"] == [{"n": 5000}]


@pytest.mark.anyio
async def test_guardrails_apply():
    assert "Error" in await call("run_readonly_sql", sql="DROP TABLE fact_orders")
    assert "Error" in await call("run_readonly_sql", sql="SELECT * FROM dim_customer")
    assert "Unknown table" in await call("describe_table", table="passwords")
