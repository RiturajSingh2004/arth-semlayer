"""Google ADK (Python) agent connected to arth-semlayer with role-binding guardrails."""
import os

from google.adk.agents import Agent

from semlayer.adk import create_adk_mcp_toolset, make_role_binding_callback

# Option 1: Remote Streamable HTTP MCP server with JWT-bound role (recommended for production)
if os.getenv("SEMLAYER_MCP_URL"):
    toolset = create_adk_mcp_toolset(
        url=os.environ["SEMLAYER_MCP_URL"],
        bearer_token=os.getenv("SEMLAYER_JWT_TOKEN"),
    )
    before_tool = make_role_binding_callback(server_bound=True, strict=True)
else:
    # Option 2: Local stdio MCP server with session-state role binding
    toolset = create_adk_mcp_toolset(command="semlayer", args=("serve",))
    before_tool = make_role_binding_callback(
        state_key="semlayer_role",
        default_role=os.getenv("SEMLAYER_DEFAULT_ROLE", "finance"),
        strict=True,
    )

root_agent = Agent(
    model="gemini-flash-latest",
    name="arth_semlayer_agent",
    instruction=(
        "Answer business metric questions using only the certified semantic layer tools. "
        "Cite metric name and version in every numerical answer, and call report_gap when "
        "no certified metric matches the question."
    ),
    tools=[toolset],
    before_tool_callback=before_tool,
)
