# Changelog

All notable changes to `arth-semlayer` are documented in this file.

## [0.2.0] - 2026-12-07

### Added
- **Streamable HTTP MCP transport with per-request server-side RBAC (`semlayer serve --transport http`)**:
  - Serves the governed MCP server over Streamable HTTP (`/mcp`) with a `/healthz` readiness endpoint.
  - Supports zero-dependency HS256 Bearer JWT verification (`--jwt-secret`, `--jwt-role-claim`, issuer/audience/expiry validation, `alg: none` rejection) and gateway-authenticated headers (`--role-header`, `--gateway-secret`, GCP IAP identity prefix stripping, and `role_map`).
  - Binds authenticated caller roles per request via `contextvars` so LLM-supplied `as_role` spoofing attempts are rejected automatically.
- **Read-only PostgreSQL warehouse adapter (`SEMLAYER_WAREHOUSE=postgres`, optional extra `arth-semlayer[postgres]`)**:
  - Validates single-`SELECT` ASTs via `sqlglot`, qualifies tables to the configured schema, rewrites `list_contains` to `= ANY(%s)` and `DATE_TRUNC` to PostgreSQL syntax, enforces `default_transaction_read_only=on` and `statement_timeout`, and supports `semlayer ingest --from-pg-stats` via `pg_stat_statements`.
- **Zero-friction onboarding CLI**:
  - `semlayer init [--warehouse duckdb|bigquery|postgres] [--introspect]`: writes `semlayer.yaml` and optionally bootstraps draft entities, edges, row-count/numeric metrics, and sensitive-column `deny_dims` rules directly from warehouse schema without requiring a query log.
  - `semlayer import-dbt <semantic_manifest.json>`: imports dbt MetricFlow primary/foreign entities, edges, and simple/ratio/derived metrics into draft YAML definitions ready for human review and certification.
- **Google ADK integration module (`semlayer.adk`) & multi-framework examples**:
  - Added `create_adk_mcp_toolset` (Streamable HTTP + stdio) and `make_role_binding_callback` (`before_tool_callback` enforcing verified session-state roles).
  - Added ready-to-run examples under `examples/integrations/` for Google ADK (Python & TypeScript), Claude Desktop / Cursor, PydanticAI, OpenAI Agents SDK, and LangChain.

### Changed
- Broadened Python support to **`>=3.11`** (Python 3.11, 3.12, 3.13) with modular optional extras (`[gcp]`, `[postgres]`, `[adk]`, `[all]`).
- Updated `server.json` and `SECURITY.md` for `v0.2.0`.

## [0.1.0] - 2026-11-27

### Added
- Initial public release of `arth-semlayer` on PyPI and MCP Registry.
- Certification-gated semantic layer (`draft -> certified <-> suspended -> deprecated`) with default-deny RBAC, row-level filters, `deny_dims`, entity-graph traversal, conflict detection, drift monitoring, canary probes, BigQuery MCP (`execute_sql_readonly` + `dryRun` byte cap), DuckDB offline warehouse, FastAPI + HTMX Governance UI, and reproducible Gemini/Qwen benchmarks.
