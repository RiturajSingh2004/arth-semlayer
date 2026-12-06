# Security & Threat Model

`arth-semlayer` is designed around fail-closed execution: agents never receive warehouse credentials, never run raw SQL, and can only query human-certified definitions permitted for their verified role.

## Controls Enforced in Code

| Threat | Code-Enforced Control |
|---|---|
| **Raw SQL bypass** | Zero SQL tools exposed over MCP; DuckDB opens `read_only=True`; BigQuery MCP invokes only `execute_sql_readonly`; PostgreSQL opens with `default_transaction_read_only=on`. |
| **Role spoofing / prompt injection** | `semlayer serve --role` binds a static role for stdio; Streamable HTTP binds roles per request from verified HS256 Bearer JWTs (`--jwt-secret`, rejecting `alg: none` and missing `exp`) or gateway-authenticated headers (`--role-header` + `--gateway-secret` + `role_map`) via `ContextVar`, rejecting caller-supplied `as_role`. Google ADK `make_role_binding_callback` enforces session-state roles before tool invocation. |
| **SQL injection via filters / keys** | DuckDB uses `?` parameters; PostgreSQL validates a single-`SELECT` AST via `sqlglot` and uses DB-API `%s` parameters; BigQuery MCP binds typed scalar/flat-list `sqlglot` AST literals and re-parses rendered SQL under the BigQuery dialect. |
| **Indirect RBAC bypass & fan-out** | `ratio` and `derived` metrics check RBAC, `row_filter`, and `deny_dims` on every transitive input metric. `<Entity>.<dim>` joins require safe `many_to_one`/`one_to_one` edges and unrestricted access on the joined table; `one_to_many` fan-out joins are refused. |
| **Runaway scans & DoS** | BigQuery runs pre-flight `dryRun` capped at `bq_max_bytes` and refuses incomplete/truncated results; PostgreSQL enforces `statement_timeout`; all warehouses enforce `max_rows`, `max_groups`, and `max_filter_list`. |
| **Broken live definitions** | `semlayer canary` probes certified metrics with `LIMIT 0` and automatically transitions broken definitions (and dependents) to `State.suspended` (never served). |
| **DNS rebinding (HTTP MCP)** | Localhost `127.0.0.1` enables DNS-rebinding protection automatically; cloud `0.0.0.0` deployments support strict Host allowlists via `--allowed-hosts` (`421 Misdirected Request` on mismatch). |

## Data Handling & Privacy

- **Usage logs (`definitions/_state/usage.jsonl`):** Record metric names, timestamps, events, and caller **roles** only—never end-user identities or query result rows.
- **Structured telemetry (`--log-json`):** Emits single-line Cloud Logging JSON to `stderr` (never `stdout`, preserving stdio MCP JSON-RPC framing).
- **LLM data boundaries:** LLMs are used only during `draft` (wording descriptions) and `eval`. Values of sensitive columns (`policy.SENSITIVE`) are stripped from eval prompts. Use `--no-llm` (`llm_provider: none`) or local `ollama` / `openai` endpoints to keep all schema metadata inside your network.

## Operational Boundaries

- When neither `--role` nor HTTP auth (`--jwt-secret` / `--role-header`) is set, roles are caller-asserted (`as_role`) for local development and evaluation only.
- Built-in JWT verification supports symmetric `HS256`; for asymmetric OIDC/JWKS (`RS256`/`ES256`), terminate validation at Cloud Run IAM, IAP, or an API gateway and forward the verified identity header with `--role-header`, `--gateway-secret`, and `role_map`.

See [`SECURITY.md`](https://github.com/RiturajSingh2004/arth-semlayer/blob/main/SECURITY.md) for the complete control table.
