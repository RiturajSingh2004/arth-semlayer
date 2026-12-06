# Framework Integrations

`arth-semlayer` exposes a standard MCP server over **stdio** (`semlayer serve`) and **Streamable HTTP** (`semlayer serve --transport http`), so any MCP-compatible agent framework can consume certified metrics without raw SQL access.

## Start the Governed MCP Server

### Local stdio (single-role strict mode)
```bash
uvx arth-semlayer serve --role finance
```

### Remote Streamable HTTP with Bearer JWT role binding
```bash
SEMLAYER_JWT_SECRET="replace-with-strong-secret" \
  uvx arth-semlayer serve --transport http --host 127.0.0.1 --port 8000
```

## Examples in This Directory

| Framework | File | Transport |
|---|---|---|
| Google ADK (Python) | [`adk_python.py`](adk_python.py) | Streamable HTTP or stdio + `before_tool_callback` role binding |
| Google ADK (TypeScript) | [`adk_typescript.ts`](adk_typescript.ts) | Streamable HTTP (`MCPToolset`) |
| Claude Desktop / Cursor | [`claude_desktop_config.json`](claude_desktop_config.json) | stdio (`uvx arth-semlayer`) |
| PydanticAI | [`pydantic_ai_example.py`](pydantic_ai_example.py) | Streamable HTTP (`MCPServerStreamableHTTP`) |
| OpenAI Agents SDK | [`openai_agents_example.py`](openai_agents_example.py) | Streamable HTTP (`MCPServerStreamableHttp`) |
| LangChain | [`langchain_example.py`](langchain_example.py) | Streamable HTTP (`MultiServerMCPClient`) |
