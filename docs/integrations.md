# Framework Integrations

`arth-semlayer` speaks standard Model Context Protocol (MCP) over **stdio** (`semlayer serve`) and **Streamable HTTP** (`semlayer serve --transport http`), so any MCP-compatible agent framework or IDE client can consume certified metrics without raw SQL access.

Complete runnable files live in [`examples/integrations/`](https://github.com/RiturajSingh2004/arth-semlayer/tree/main/examples/integrations).

## Start the Governed MCP Server

=== "Streamable HTTP (JWT Auth)"

    ```bash
    SEMLAYER_JWT_SECRET="replace-with-strong-secret" \
      uvx arth-semlayer serve --transport http --host 127.0.0.1 --port 8000
    ```

=== "Local stdio (Bound Role)"

    ```bash
    uvx arth-semlayer serve --role finance
    ```

---

## Connect Your Agent Framework

=== "Google ADK (Python)"

    Install the optional ADK helper (`pip install "arth-semlayer[adk]"`) to wire `McpToolset` and enforce verified session-state roles via `before_tool_callback`:

    ```python
    import os
    from google.adk.agents import Agent
    from semlayer.adk import create_adk_mcp_toolset, make_role_binding_callback

    toolset = create_adk_mcp_toolset(
        url=os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
        bearer_token=os.getenv("SEMLAYER_JWT_TOKEN"),
    )

    root_agent = Agent(
        model="gemini-flash-latest",
        name="arth_semlayer_agent",
        instruction=(
            "Answer business metric questions using only certified semantic layer tools. "
            "Cite metric name and version, and call report_gap when no metric matches."
        ),
        tools=[toolset],
        before_tool_callback=make_role_binding_callback(server_bound=True, strict=True),
    )
    ```

=== "Google ADK (TypeScript)"

    ```typescript
    import { LlmAgent, MCPToolset } from "@google/adk";

    const rootAgent = new LlmAgent({
      model: "gemini-flash-latest",
      name: "arth_semlayer_agent",
      instruction:
        "Answer business metric questions using only certified semantic layer tools. " +
        "Cite metric name and version, and call report_gap when no metric matches.",
      tools: [
        new MCPToolset({
          type: "StreamableHTTPConnectionParams",
          url: process.env.SEMLAYER_MCP_URL ?? "http://127.0.0.1:8000/mcp",
          headers: process.env.SEMLAYER_JWT_TOKEN
            ? { Authorization: `Bearer ${process.env.SEMLAYER_JWT_TOKEN}` }
            : undefined,
        }),
      ],
    });

    export { rootAgent };
    ```

=== "Claude Desktop / Cursor"

    Add to `claude_desktop_config.json`:

    ```json
    {
      "mcpServers": {
        "arth-semlayer": {
          "command": "uvx",
          "args": ["arth-semlayer", "serve", "--role", "finance"],
          "env": {
            "SEMLAYER_WAREHOUSE": "duckdb"
          }
        }
      }
    }
    ```

=== "PydanticAI"

    ```python
    import os
    from pydantic_ai import Agent
    from pydantic_ai.mcp import MCPServerStreamableHTTP

    server = MCPServerStreamableHTTP(
        url=os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
        headers={"Authorization": f"Bearer {os.environ['SEMLAYER_JWT_TOKEN']}"},
    )
    agent = Agent("google-gla:gemini-3.7-flash", toolsets=[server])
    ```

=== "OpenAI Agents SDK"

    ```python
    import os
    from agents import Agent
    from agents.mcp import MCPServerStreamableHttp

    server = MCPServerStreamableHttp(
        name="arth-semlayer",
        params={
            "url": os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
            "headers": {"Authorization": f"Bearer {os.environ['SEMLAYER_JWT_TOKEN']}"},
        },
    )
    ```

=== "LangChain"

    ```python
    import os
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient(
        {
            "arth-semlayer": {
                "transport": "streamable_http",
                "url": os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
                "headers": {"Authorization": f"Bearer {os.environ['SEMLAYER_JWT_TOKEN']}"},
            }
        }
    )
    ```
