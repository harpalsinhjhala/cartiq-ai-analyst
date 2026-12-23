# Use CartIQ from Claude Desktop (MCP)

The MCP server gives any MCP client four read-only tools: `list_tables`, `describe_table`, `get_metric` and `run_readonly_sql`. They use the same SQL validator and locked database as the app. No LLM key is needed, because the client brings its own model.

1. Run `.\tasks.ps1 setup` (Windows) or `make setup`.
2. In Claude Desktop open **Settings → Developer → Edit Config** and add this, with your own path:

```json
{
  "mcpServers": {
    "cartiq": {
      "command": "C:\\path\\to\\cartiq-ai-analyst\\.venv\\Scripts\\python.exe",
      "args": ["-m", "cartiq.mcp_server.server"]
    }
  }
}
```

On macOS and Linux the command is `/path/to/cartiq-ai-analyst/.venv/bin/python`.

3. Restart Claude Desktop and ask: *"Use cartiq: which campaigns had a ROAS below 1.95?"*

What was tested: all four tools and the guardrails, through an MCP client session in [tests/test_mcp_server.py](../tests/test_mcp_server.py).
