import { LlmAgent, MCPToolset } from "@google/adk";

const serverUrl = process.env.SEMLAYER_MCP_URL ?? "http://127.0.0.1:8000/mcp";
const jwtToken = process.env.SEMLAYER_JWT_TOKEN;

const rootAgent = new LlmAgent({
  model: "gemini-flash-latest",
  name: "arth_semlayer_agent",
  instruction:
    "Answer business metric questions using only the certified semantic layer tools. " +
    "Cite the metric name and version in every numerical answer, and call report_gap when " +
    "no certified metric fits.",
  tools: [
    new MCPToolset({
      type: "StreamableHTTPConnectionParams",
      url: serverUrl,
      headers: jwtToken ? { Authorization: `Bearer ${jwtToken}` } : undefined,
    }),
  ],
});

export { rootAgent };
