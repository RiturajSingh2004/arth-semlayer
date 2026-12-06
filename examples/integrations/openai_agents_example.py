"""OpenAI Agents SDK connected to arth-semlayer over Streamable HTTP MCP."""
import asyncio
import os

from agents import Agent, Runner
from agents.mcp import MCPServerStreamableHttp


async def main() -> None:
    headers = {}
    if token := os.getenv("SEMLAYER_JWT_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"

    async with MCPServerStreamableHttp(
        name="arth-semlayer",
        params={
            "url": os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
            "headers": headers,
        },
    ) as server:
        agent = Agent(
            name="Governed Analytics Assistant",
            instructions=(
                "Use certified semantic layer tools only. Cite metric name and version "
                "in every answer, and call report_gap for uncertified questions."
            ),
            mcp_servers=[server],
        )
        result = await Runner.run(agent, "What is our certified revenue by payment method?")
        print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())
