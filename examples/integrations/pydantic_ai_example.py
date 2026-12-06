"""PydanticAI agent connected to arth-semlayer over Streamable HTTP MCP."""
import asyncio
import os

from pydantic_ai import Agent
from pydantic_ai.mcp import MCPServerStreamableHTTP


async def main() -> None:
    headers = {}
    if token := os.getenv("SEMLAYER_JWT_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"

    server = MCPServerStreamableHTTP(
        url=os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
        headers=headers or None,
    )
    agent = Agent(
        "google-gla:gemini-3.7-flash",
        toolsets=[server],
        instructions=(
            "Use certified semantic layer tools only. Cite metric name and version, "
            "and call report_gap if no certified metric answers the question."
        ),
    )
    async with agent:
        result = await agent.run("What is our certified revenue by payment method?")
        print(result.output)


if __name__ == "__main__":
    asyncio.run(main())
