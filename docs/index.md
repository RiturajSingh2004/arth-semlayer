# ARTH: Semantic Layer

<div class="arth-hero">
  <div class="arth-pill">v0.2.0 &middot; Apache-2.0 &middot; MCP + RBAC</div>
  <p>
    Certification-gated semantic layer MCP server for <strong>BigQuery</strong>, <strong>PostgreSQL</strong>, and <strong>DuckDB</strong> with default-deny RBAC.
    Definitions are drafted from schemas, dbt MetricFlow models, or query logs, certified by humans, and served to AI agents with zero raw SQL exposure.
  </p>
</div>

## Core Guarantees

<div class="arth-grid">
  <div class="arth-card">
    <div class="arth-card-title">Zero Raw SQL Surface</div>
    <div class="arth-card-desc">Agents only see 9 governed MCP tools. Draft, suspended, and deprecated metrics are never served.</div>
  </div>
  <div class="arth-card">
    <div class="arth-card-title">Server-Bound RBAC</div>
    <div class="arth-card-desc">Default-deny rules with row filters and <code>deny_dims</code>, enforced per-process (<code>--role</code>) or per-request via HS256 JWT &amp; gateway headers.</div>
  </div>
  <div class="arth-card">
    <div class="arth-card-title">Safe Multi-Warehouse SQL</div>
    <div class="arth-card-desc">Offline DuckDB, Google BigQuery MCP (<code>execute_sql_readonly</code> + <code>dryRun</code> byte cap), and read-only PostgreSQL via <code>sqlglot</code> ASTs.</div>
  </div>
  <div class="arth-card">
    <div class="arth-card-title">Sub-Minute Onboarding</div>
    <div class="arth-card-desc">Bootstrap directly from schema (<code>semlayer init --introspect</code>) or import dbt MetricFlow (<code>semlayer import-dbt</code>).</div>
  </div>
</div>

## 60-Second Quickstart

```bash
# Install from PyPI (Python 3.11+)
pip install arth-semlayer
# Optional warehouse / framework extras:
# pip install "arth-semlayer[gcp,postgres,adk]"

# Run the governed stdio MCP server directly via uvx
uvx arth-semlayer serve --role finance

# Or run a Streamable HTTP MCP server with HS256 Bearer JWT auth
SEMLAYER_JWT_SECRET="replace-with-strong-secret" \
  uvx arth-semlayer serve --transport http --host 127.0.0.1 --port 8000
```

## Documentation Reference

<div class="arth-grid">
  <a class="arth-card" href="onboarding-and-dbt/">
    <div class="arth-card-title">Onboarding &amp; dbt &rarr;</div>
    <div class="arth-card-desc"><code>semlayer init --introspect</code>, <code>semlayer import-dbt</code>, query-log mining, conflict resolution, and certification.</div>
  </a>
  <a class="arth-card" href="warehouses/">
    <div class="arth-card-title">Warehouses &rarr;</div>
    <div class="arth-card-desc">DuckDB, Google BigQuery MCP (<code>execute_sql_readonly</code> + Dataplex), and read-only PostgreSQL setup.</div>
  </a>
  <a class="arth-card" href="authentication-and-http/">
    <div class="arth-card-title">HTTP MCP &amp; Auth &rarr;</div>
    <div class="arth-card-desc">Streamable HTTP <code>/mcp</code> &amp; <code>/healthz</code>, HS256 JWT minting, Cloud Run IAP headers, <code>role_map</code>, and <code>--allowed-hosts</code>.</div>
  </a>
  <a class="arth-card" href="integrations/">
    <div class="arth-card-title">Framework Integrations &rarr;</div>
    <div class="arth-card-desc">Copy-paste setups for Google ADK (Python &amp; TypeScript), Claude Desktop, PydanticAI, OpenAI Agents SDK, and LangChain.</div>
  </a>
  <a class="arth-card" href="reference/">
    <div class="arth-card-title">MCP, YAML &amp; CLI Reference &rarr;</div>
    <div class="arth-card-desc">All 9 MCP tools, filter/time-grain operators, <code>Metric</code>/<code>Entity</code>/<code>Edge</code>/<code>Rule</code> YAML schemas, CLI commands, and env vars.</div>
  </a>
  <a class="arth-card" href="governance-and-benchmarks/">
    <div class="arth-card-title">Governance &amp; Benchmarks &rarr;</div>
    <div class="arth-card-desc">Governance Console UI, canary <code>LIMIT 0</code> probes, drift monitoring, Cloud Run serving, and empirical Gemini/BigQuery results.</div>
  </a>
  <a class="arth-card" href="security/">
    <div class="arth-card-title">Security &amp; Threat Model &rarr;</div>
    <div class="arth-card-desc">Complete threat matrix, SQL injection/fan-out/RBAC controls, data handling, and operational boundaries.</div>
  </a>
</div>
