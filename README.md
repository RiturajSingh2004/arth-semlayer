# ARTH: Semantic Layer

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/RiturajSingh2004/arth-semlayer/blob/main/notebooks/certified_bigquery_mcp.ipynb)
[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-e8652b)](https://riturajsingh2004.github.io/arth-semlayer/)
[![PyPI](https://img.shields.io/pypi/v/arth-semlayer)](https://pypi.org/project/arth-semlayer/)

Repository: `arth-semlayer` · PyPI: `arth-semlayer` · Commands: `semlayer` / `arth-semlayer` (`uvx arth-semlayer ...`) · Python `>=3.11`

Governed semantic layer between AI agents and your data. Definitions are drafted automatically from your schema and query log, humans certify them, and agents can only use certified ones.

- **Multi-warehouse + local fallback:** DuckDB local default warehouse, Google's managed BigQuery MCP server (`https://bigquery.googleapis.com/mcp`), and read-only PostgreSQL (`arth-semlayer[postgres]`), with Gemini API default LLM (`ollama`/`openai` secondary local options)
- **Zero-friction onboarding:** Bootstrap from schema (`semlayer init --introspect`), import dbt MetricFlow (`semlayer import-dbt semantic_manifest.json`), or mine query logs (`semlayer ingest` / `--from-bq-jobs` / `--from-pg-stats`)
- **Dual MCP transports with server-bound RBAC:** `stdio` (`semlayer serve --role <role>`) and Streamable HTTP (`semlayer serve --transport http`) with per-request HS256 JWT or gateway-header role binding
- **Agents never touch the warehouse.** They call `semlayer`'s MCP server; certification and policy are enforced there.

## Quickstart (local DuckDB or `uvx`)
```bash
# Zero-install via uvx (PyPI)
pip install arth-semlayer            # or: pip install "arth-semlayer[gcp,postgres,adk]"
uvx arth-semlayer serve --role finance

# Local repository checkout
uv sync
uv run semlayer demo          # seeds DuckDB + query log, runs the loop, auto-certifies (DEMO ONLY)
uv run semlayer eval --oracle # 33-question eval of the certified layer (no LLM key needed)
uv run semlayer serve --web   # review UI + JSON API on :8000
uv run semlayer serve         # MCP server (stdio) for agents
uv run semlayer serve --transport http --port 8000  # Streamable HTTP MCP server (/mcp, /healthz)
uv run pytest                 # unit + fake-server suite (runs offline with no keys)
```
Run every command from the project root. Local prerequisites: [uv](https://docs.astral.sh/uv/) (DuckDB and SQLite are bundled).

## LLM configuration (Gemini default, local models secondary)
`semlayer` uses an LLM for two things only: wording metric descriptions/explanations during `draft`, and running the LLM `eval` arms. It never changes metric SQL logic.

### 1. Default: Gemini API via AI Studio (`gemini-3.5-flash-lite`)
Put your AI Studio `GEMINI_API_KEY` in `.env` (git-ignored) or your environment. `semlayer.yaml` defaults to:
```yaml
llm_provider: gemini                 # gemini | ollama | openai | none
llm_model: gemini-3.5-flash-lite
llm_max_tokens: 512
llm_reasoning_effort: low
```
`GEMINI_API_KEY` authenticates directly against `https://generativelanguage.googleapis.com/v1beta/openai` and works alongside GCP Application Default Credentials used by `BigQueryMCP`.

### 2. Secondary option: Local models (`ollama` or `openai`)
Switch to local inference with config changes only in `semlayer.yaml`:
```yaml
llm_provider: ollama                 # or "openai" for llama.cpp (:8080/v1), LM Studio (:1234/v1), vLLM
llm_model: qwen3.5:9b
# llm_url: http://localhost:11434
```
Override without editing files via `SEMLAYER_LLM_PROVIDER`, `SEMLAYER_LLM_MODEL`, `SEMLAYER_LLM_URL`, or disable the LLM with `--no-llm` / `SEMLAYER_LLM_PROVIDER=none`. Without a key or running local server, `draft` and `demo` warn once and fall back to heuristic descriptions; LLM `eval` fails fast or aborts cleanly on quota errors (`ADR-029`).

## GCP & BigQuery over MCP
Install the optional GCP auth dependency and sign into your GCP project:
```bash
uv sync --extra gcp
gcloud auth login --update-adc
gcloud config set project YOUR_PROJECT_ID
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
gcloud services enable bigquery.googleapis.com iamcredentials.googleapis.com --project=YOUR_PROJECT_ID
gcloud beta services mcp enable bigquery.googleapis.com --project=YOUR_PROJECT_ID
```
Seed the `jaffle_shop` tables into BigQuery and verify over MCP:
```bash
uv run python scripts/bq_seed.py --project YOUR_PROJECT_ID --dataset jaffle_shop
SEMLAYER_WAREHOUSE=bigquery SEMLAYER_BQ_PROJECT=YOUR_PROJECT_ID uv run semlayer eval --oracle
SEMLAYER_BQ_PROJECT=YOUR_PROJECT_ID uv run python scripts/mcp_check.py --warehouse bigquery
```
Or set `warehouse: bigquery` (and optional `bq_service_account` for read-only service-account impersonation) in `semlayer.yaml`.

### Cloud-Native GCP Operations (Zero Extra Dependencies)
- **Ingest BigQuery Job History & Dataplex Policy Tags:** Pull historical `SELECT` queries from `INFORMATION_SCHEMA.JOBS_BY_PROJECT` and auto-draft `deny_dims` rules from Dataplex policy tags (`INFORMATION_SCHEMA.COLUMN_FIELD_PATHS`):
  ```bash
  SEMLAYER_WAREHOUSE=bigquery SEMLAYER_BQ_PROJECT=YOUR_PROJECT_ID uv run semlayer ingest --from-bq-jobs --bq-days 30
  uv run semlayer draft --roles finance,eu_analyst
  ```
- **BigQuery Materialized View Advisor:** Generate ready-to-review BigQuery MV DDL for high-demand certified metrics:
  ```bash
  uv run semlayer feedback --recommend-mv --project YOUR_PROJECT_ID --dataset jaffle_shop
  ```
- **Cloud Run + Secret Manager + Scheduled Canary + Cloud Logging JSON:** Pass `--log-json` (`SEMLAYER_LOG_JSON=1`) for structured Cloud Logging output and deploy with [`deploy/cloudrun/`](deploy/cloudrun/README.md).

## Real workflow (humans in the loop)
```bash
uv run python examples/jaffle_shop/seed.py
uv run semlayer ingest
uv run semlayer draft --roles finance,analyst
uv run semlayer review                          # ranked queue (by demand)
uv run semlayer conflicts                       # variants / duplicates with ranked options
uv run semlayer conflicts --split active_customers --names a_v1=active_30d a_v2=active_paid
uv run semlayer certify revenue --accept-suggested
uv run semlayer rule-add finance_all --role finance
uv run semlayer rule-add eu_customers --role eu_analyst --metric customer_count --row-filter "region = 'EU'"
uv run semlayer certify finance_all --kind rule --owner security
uv run semlayer edit revenue entity=Customer entity_key=customer_id time_dimension=paid_at synonyms=sales,turnover
uv run semlayer metric-add aov --type ratio --numerator revenue --denominator order_count --dimensions method
uv run semlayer certify aov --owner alice
uv run semlayer canary                          # probes certified metrics (LIMIT 0); suspends broken ones
uv run semlayer serve --role finance            # strict role-bound MCP server (rejects caller as_role)
uv run semlayer drift --values
uv run semlayer feedback
```

## Streamable HTTP MCP & Per-Request Auth (Production Serving)
Serve the governed MCP endpoint over Streamable HTTP (`/mcp`, with `/healthz` readiness probe) so multi-user agents authenticate with verified server-side roles instead of self-asserting `as_role`:
```bash
# Option A: HS256 Bearer JWT role binding
SEMLAYER_JWT_SECRET="replace-with-strong-secret" \
  uv run semlayer serve --transport http --host 127.0.0.1 --port 8000

# Option B: Trusted gateway / Cloud Run IAP identity header + shared gateway secret
SEMLAYER_ROLE_HEADER="X-Semlayer-Role" SEMLAYER_GATEWAY_SECRET="replace-with-gateway-secret" \
  uv run semlayer serve --transport http --host 0.0.0.0 --port 8000
```

## PostgreSQL Warehouse & dbt Onboarding
Install the optional PostgreSQL driver (`uv sync --extra postgres` or `pip install 'arth-semlayer[postgres]'`) and bootstrap directly from your schema or dbt MetricFlow manifest:
```bash
# Bootstrap semlayer.yaml + draft entities/metrics/rules from a live schema (no query log needed)
SEMLAYER_PG_DSN="postgresql://readonly@localhost:5432/analytics" \
  uv run semlayer init --warehouse postgres --pg-schema public --roles finance,analyst --introspect

# Or import an existing dbt MetricFlow semantic_manifest.json into draft definitions
uv run semlayer import-dbt path/to/target/semantic_manifest.json
```

## Integrations & Examples
- **Framework Integration Snippets (ADK Python & TypeScript, Claude Desktop, PydanticAI, OpenAI Agents SDK, LangChain):** [`examples/integrations/`](examples/integrations/README.md) — includes `semlayer.adk` (`create_adk_mcp_toolset` + `make_role_binding_callback`).
- **Interactive Colab / Vertex AI Notebook:** [`notebooks/certified_bigquery_mcp.ipynb`](notebooks/certified_bigquery_mcp.ipynb) ([Open in Colab](https://colab.research.google.com/github/RiturajSingh2004/arth-semlayer/blob/main/notebooks/certified_bigquery_mcp.ipynb)) — self-contained walkthrough connecting Gemini (`google-genai` on Vertex AI) to the governed MCP server over BigQuery MCP with an offline DuckDB toggle.
- **Google ADK Agent (`McpToolset` + FastAPI / Cloud Run):** [`examples/adk_agent/`](examples/adk_agent/README.md) — standalone deployable ADK `LlmAgent` wired to the governed stdio MCP server with Dockerfile and 27 offline tests (`cd examples/adk_agent && uv sync --dev && uv run pytest`).

## CLI Command Reference (`semlayer` / `arth-semlayer`)
| Subcommand | Purpose |
|---|---|
| `init` | Generate `semlayer.yaml` and (`--introspect`) bootstrap draft entities, FK edges, starter metrics, and PII `deny_dims` rules from schema |
| `import-dbt` | Import dbt MetricFlow `semantic_manifest.json` (entities, edges, `create_metric` measures, `simple`/`ratio`/`derived` metrics) as drafts |
| `ingest` | Snapshot schema + historical `SELECT` queries (local `.jsonl`/`.sql`, `--from-bq-jobs`, or `--from-pg-stats`) + Dataplex policy tags |
| `draft` | Mine ingested queries into metric drafts with column lineage, owner hints, and optional LLM descriptions |
| `review` / `conflicts` | Inspect ranked pending drafts/revisions and resolve variant/duplicate metric formulas (`--pick` / `--split`) |
| `metric-add` / `rule-add` | Stage custom `simple`, `ratio`, or `derived` metrics and default-deny RBAC rules (`row_filter`, `deny_dims`) |
| `certify` / `reject` / `edit` | Promote drafts/revisions to `certified` (requires `--owner`), reject drafts, or stage pending edits |
| `canary` / `drift` | Probe certified metrics with `LIMIT 0` (auto-suspending broken definitions) and detect schema/query/value drift |
| `serve` | Run `stdio` MCP (default), Streamable HTTP MCP (`--transport http` with JWT/header auth), or Ryoku Governance Console (`--web`) |
| `feedback` / `policy-replay` | Cluster agent gap reports, emit BigQuery Materialized View DDL (`--recommend-mv`), and replay access rules against history |
| `eval` / `demo` / `reindex` | Run reproducible benchmark arms (`oracle`, `layer`, `baseline`), run the one-shot local demo, or rebuild `index.db` |

## Layout
```
src/semlayer/  core warehouse ingest lineage draft conflicts registry compiler graph policy monitor serve adk cli evaluate demo
docs/                   authentication-and-http.md, warehouses.md, onboarding-and-dbt.md
examples/integrations/  ADK (Python & TypeScript), Claude Desktop, PydanticAI, OpenAI Agents SDK, LangChain
examples/jaffle_shop/   seed.py (data + query log with deliberate conflicts)
examples/adk_agent/     Google ADK LlmAgent + governed MCP server + Dockerfile
notebooks/              certified_bigquery_mcp.ipynb (Vertex AI / Colab walkthrough)
eval/                   questions.yaml, heldout.yaml (+ generators)
definitions/            the registry (YAML, Git-friendly)
scripts/                manual_run.sh, mcp_check.py, bq_seed.py
skills/semlayer/        SKILL.md for agents
tests/
```

## Documentation
- **Live Docs Site:** [`docs/`](https://riturajsingh2004.github.io/arth-semlayer/) ([`docs/onboarding-and-dbt.md`](docs/onboarding-and-dbt.md) · [`docs/warehouses.md`](docs/warehouses.md) · [`docs/authentication-and-http.md`](docs/authentication-and-http.md) · [`docs/reference.md`](docs/reference.md) · [`docs/governance-and-benchmarks.md`](docs/governance-and-benchmarks.md) · [`docs/security.md`](docs/security.md) · [`examples/integrations/README.md`](examples/integrations/README.md))
- **Architecture & Governance Specs:** [`ARCHITECTURE.md`](ARCHITECTURE.md) · [`SECURITY.md`](SECURITY.md) · [`ADR.md`](ADR.md) · [`EVAL.md`](EVAL.md) · [`PLAN.md`](PLAN.md) · [`CHANGELOG.md`](CHANGELOG.md) · [`GEMINI.md`](GEMINI.md)

<!-- mcp-name: io.github.RiturajSingh2004/arth-semlayer -->
