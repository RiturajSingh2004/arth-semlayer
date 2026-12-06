# MCP Tools, YAML Schema & CLI Reference

Complete technical reference for the 9 governed MCP tools, the 4 Git-tracked YAML definition schemas, all CLI subcommands, and `semlayer.yaml` / environment configuration.

---

## MCP Tool Surface (9 Tools — Zero Raw SQL)

Agents never receive raw SQL tools or warehouse credentials. Every quantitative answer flows through these certified tools:

| Tool | Parameters | Purpose |
|---|---|---|
| `list_metrics` | `limit: int \| None`, `offset: int = 0` | Paginated list of certified metrics, dimensions, `time_dimension`, synonyms, version, and entity link. |
| `search_metrics` | `query: str`, `k: int = 10` | Offline BM25 full-text search (SQLite FTS5) over metric names, concepts, descriptions, dimensions, and synonyms. |
| `describe_metric` | `name: str` | Full definition, SQL expression, owner, version, filters, `time_dimensions`, `joinable_dimensions`, lineage, and explanation. |
| `query_metric` | `metric`, `as_role=""`, `dims`, `filters`, `entity_keys`, `time_grain`, `time_range`, `order_by`, `limit` | Compute one certified metric (`simple`, `ratio`, or `derived`) under default-deny RBAC. Omit `as_role` when server role-binding is active. |
| `query_metrics` | `metrics: list[str]`, `as_role=""`, `dims`, `filters`, `entity_keys`, `time_grain`, `time_range`, `order_by`, `limit` | Compute multiple certified metrics at a shared grain via per-leaf CTEs (`FULL OUTER JOIN ... IS NOT DISTINCT FROM`) without fan-out multiplication. |
| `describe_graph` | *(none)* | Lists certified entities, their filterable dimensions, relationships, and edge cardinalities. |
| `traverse_graph` | `start: str`, `path: list[str]`, `as_role=""`, `filters: dict \| None` | Multi-hop FK traversal returning matching entity keys to pass as `entity_keys` to `query_metric`. Requires an unrestricted role. |
| `report_gap` | `question: str`, `as_role=""`, `reason: str = ""` | Records an unanswerable user question verbatim into `usage.jsonl` for `semlayer feedback` gap clustering. |
| `report_issue` | `metric: str`, `note: str`, `as_role=""` | Flags a suspected metric discrepancy for human reviewers. |

### Query Parameters (`query_metric` & `query_metrics`)

- **Dimensions (`dims`):** Local certified dimensions (e.g. `["method"]`) or safe many-to-one joined dimensions using `<Entity>.<column>` (e.g. `["Customer.region"]`). One-to-many fan-out joins are refused.
- **Filter operators (`filters`):** Accepts shorthand equality dicts (`{"method": "card"}`), operator dicts (`{"method": {"in": ["card", "bank"]}}`), or structured lists (`[{"field": "paid_at", "op": "between", "value": ["2025-01-01", "2025-03-31"]}]`).
  - Categorical operators: `eq`, `ne`, `in`, `is_null`
  - Time operators: `eq`, `ne`, `in`, `gt`, `gte`, `lt`, `lte`, `between`, `is_null`
- **Time grains (`time_grain`):** `day`, `week` (ISO Monday), `month`, `quarter`, `year`.
- **Time ranges (`time_range`):** Half-open `[start, end)` via `["YYYY-MM-DD", "YYYY-MM-DD"]` or `{"start": "...", "end": "..."}`, or relative presets: `today`, `yesterday`, `last_N_days`, `this_month`, `last_month`, `this_quarter`, `last_quarter`, `this_year`, `last_year`.
- **Ordering & limits:** `order_by` accepts `"-revenue"`, `"revenue desc"`, or lists of column names; `limit` is capped at `max_rows` (default `1000`).

---

## Registry YAML Schemas (`definitions/`)

YAML files on disk are the single source of truth; the SQLite + FTS5 index (`definitions/_state/index.db`) can be rebuilt at any time via `semlayer reindex`.

### State Machine
```text
draft ──► certified ◄──► suspended
  │           │              │
  └───────────┴──────────────┴──► deprecated
```
- Only **`certified`** definitions are served to agents.
- Edits to a `certified` definition are staged under `definitions/_pending/` until re-certified (`version + 1`).

=== "Metric (Simple)"

    ```yaml
    name: revenue
    metric_type: simple
    concept: revenue
    description: Total successful payment amount.
    state: certified
    owner: finance-team
    version: 1
    table: payments
    agg: sum
    column: amount
    filters:
      - status = 'success'
    dimensions:
      - method
    time_dimension: paid_at
    synonyms:
      - sales
      - turnover
    entity: Customer
    entity_key: customer_id
    ```

=== "Metric (Ratio & Derived)"

    ```yaml
    # Ratio metric (automatically wraps denominator in NULLIF(..., 0))
    name: avg_order_value
    metric_type: ratio
    concept: avg_order_value
    description: Certified revenue per completed order.
    numerator: revenue
    denominator: order_count
    dimensions:
      - method
    time_dimension: paid_at
    ```

    ```yaml
    # Derived metric (restricted arithmetic AST over certified metric names)
    name: net_revenue
    metric_type: derived
    concept: net_revenue
    description: Revenue after estimated 5% fee deduction.
    formula: "revenue * 0.95"
    ```

=== "Entity & Edge"

    ```yaml
    # definitions/entities/Customer.yaml
    name: Customer
    table: customers
    key: id
    state: certified
    owner: data-team
    ```

    ```yaml
    # definitions/edges/customer_has_order_via_customer_id.yaml
    name: customer_has_order_via_customer_id
    src: Customer
    rel: HAS_ORDER
    dst: Order
    src_key: id
    dst_key: customer_id
    cardinality: one_to_many
    state: certified
    owner: data-team
    ```

=== "Rule (Default-Deny RBAC)"

    ```yaml
    # Allow EU analysts to query customer_count with a mandatory row filter
    name: eu_analyst_customers
    role: eu_analyst
    metric: customer_count
    effect: allow
    row_filter: "region = 'EU'"
    state: certified
    owner: security-team
    ```

    ```yaml
    # Deny sensitive dimensions across all metrics for a role
    name: finance_restrict_sensitive
    role: finance
    metric: "*"
    effect: deny
    deny_dims:
      - email
    state: certified
    owner: security-team
    ```

---

## CLI Command Reference

Both `semlayer` and `arth-semlayer` invoke the same CLI (`uvx arth-semlayer <command>`):

| Subcommand | Description |
|---|---|
| `init` | Write `semlayer.yaml` and (`--introspect`) bootstrap draft entities, edges, starter metrics, and PII `deny_dims` rules from schema. |
| `import-dbt <manifest>` | Import dbt MetricFlow `semantic_manifest.json` into draft `Entity`, `Edge`, and `Metric` YAML files. |
| `ingest` | Snapshot schema + query logs (local `.jsonl`/`.sql`, `--from-bq-jobs`, or `--from-pg-stats`) + Dataplex policy tags. |
| `draft` | Mine ingested queries into metric drafts with column lineage, owner suggestions, and optional LLM descriptions. |
| `review [name]` | Display ranked pending drafts/revisions or inspect one definition and its pending diff. |
| `conflicts` | List variant/duplicate metric clusters and resolve with `--pick <name>` or `--split <concept>`. |
| `metric-add <name>` | Add a `simple`, `ratio`, or `derived` metric draft. |
| `rule-add <name>` | Add an `allow` or `deny` RBAC rule draft (`--role`, `--metric`, `--row-filter`, `--deny-dims`). |
| `edit <name> k=v...` | Stage a pending revision against a definition without affecting live serving until re-certified. |
| `certify <name>` | Promote a draft or pending revision to `certified` (requires `--owner` or `--accept-suggested`). |
| `reject <name>` | Deprecate a draft or discard a pending revision. |
| `canary` | Probe every certified metric with `LIMIT 0` and automatically suspend broken definitions (`--dry-run` to preview). |
| `drift` | Detect schema drift, new query-log variants, and (`--values`) metric value anomalies; opens pending revisions automatically. |
| `feedback` | Summarize metric demand, clustered agent gaps, flagged issues, and (`--recommend-mv`) BigQuery Materialized View DDL. |
| `policy-replay` | Replay current/draft RBAC rules against historical usage logs before certifying. |
| `serve` | Serve `stdio` MCP (default), Streamable HTTP MCP (`--transport http`), or the Ryoku Governance Console (`--web`). |
| `eval` | Run offline or LLM evaluation arms (`--oracle`, `--arm layer\|baseline\|baseline-hints`). |
| `demo` | Seed local DuckDB `jaffle_shop` demo and auto-certify everything (demo only). |
| `reindex` | Rebuild `definitions/_state/index.db` (SQLite + FTS5) from YAML files on disk. |

---

## Configuration & Environment Variables

Settings load from `semlayer.yaml` (override path via `--config`) and environment variables (`.env` loaded automatically when present):

| Setting (`semlayer.yaml`) | Environment Variable | Default | Purpose |
|---|---|---|---|
| `warehouse` | `SEMLAYER_WAREHOUSE` | `duckdb` | `duckdb`, `bigquery`, or `postgres` |
| `bq_project` | `SEMLAYER_BQ_PROJECT` / `GOOGLE_CLOUD_PROJECT` | `""` | BigQuery data project ID |
| `bq_dataset` | `SEMLAYER_BQ_DATASET` | `jaffle_shop` | BigQuery dataset name |
| `bq_max_bytes` | `SEMLAYER_BQ_MAX_BYTES` | `100000000` | BigQuery `dryRun` scan byte cap (`0` disables) |
| `pg_dsn` | `SEMLAYER_PG_DSN` / `DATABASE_URL` | `""` | Read-only PostgreSQL DSN |
| `pg_schema` | `SEMLAYER_PG_SCHEMA` | `public` | Target PostgreSQL schema |
| `pg_statement_timeout_ms` | `SEMLAYER_PG_STATEMENT_TIMEOUT_MS` | `15000` | PostgreSQL per-query timeout (ms) |
| `bound_role` | `SEMLAYER_BOUND_ROLE` | `null` | Static server-bound role for stdio / single-tenant HTTP |
| `mcp_transport` | `SEMLAYER_MCP_TRANSPORT` | `stdio` | `stdio` or `http` (Streamable HTTP) |
| `jwt_secret` | `SEMLAYER_JWT_SECRET` | `null` | HS256 secret for Bearer JWT role binding |
| `jwt_role_claim` | `SEMLAYER_JWT_ROLE_CLAIM` | `role` | Dot-path claim holding caller role/identity |
| `role_header` | `SEMLAYER_ROLE_HEADER` | `null` | Trusted gateway identity header (e.g. IAP) |
| `gateway_secret` | `SEMLAYER_GATEWAY_SECRET` | `null` | Shared secret required alongside `role_header` |
| `allowed_hosts` | `SEMLAYER_ALLOWED_HOSTS` | `[]` | Comma-separated `Host` allowlist for HTTP MCP |
| `log_json` | `SEMLAYER_LOG_JSON` | `false` | Emit Cloud Logging structured JSON to `stderr` |
| `llm_provider` | `SEMLAYER_LLM_PROVIDER` | `gemini` | `gemini`, `ollama`, `openai`, or `none` |
| `llm_model` | `SEMLAYER_LLM_MODEL` | `gemini-3.5-flash-lite` | Model name for `draft` descriptions & `eval` |
