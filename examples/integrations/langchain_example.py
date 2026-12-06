"""LangChain agent connected to arth-semlayer via langchain-mcp-adapters."""
import asyncio
import os

from langchain_mcp_adapters.client import MultiServerMCPClient


async def main() -> None:
    headers = {}
    if token := os.getenv("SEMLAYER_JWT_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"

    client = MultiServerMCPClient(
        {
            "arth-semlayer": {
                "transport": "streamable_http",
                "url": os.getenv("SEMLAYER_MCP_URL", "http://127.0.0.1:8000/mcp"),
                "headers": headers,
            }
        }
    )
    tools = await client.get_tools()
    print("Loaded certified MCP tools:", [t.name for t in tools])


if __name__ == "__main__":
    asyncio.run(main())
