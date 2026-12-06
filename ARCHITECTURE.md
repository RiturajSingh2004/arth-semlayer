# ARCHITECTURE

## End-to-End Governance Loop
```
schema / query log / dbt semantic_manifest.json
        │
        ▼
  init / ingest / import-dbt ──► draft ──► conflicts ──► review queue ──► registry (certified YAML)
                                               ▲                                    │
                            monitor (drift) ───┘                             serve (stdio / HTTP MCP)
                            canary (LIMIT 0) ──► suspend broken                     │
                            feedback ◄────────── usage.jsonl ◄──────────────────────┴──► AI Agents
```

## MCP & Multi-Warehouse Topology
```
AI Agents (ADK, Claude, Cursor, PydanticAI, OpenAI, LangChain)
   │
   ├── MCP (stdio, local `--role`) ──────────────────────┐
   └── MCP (Streamable HTTP `/mcp`, JWT / Header RBAC) ──┼──► arth-semlayer (`Service`)
                                                         │      ├──► DuckDB (`read_only=True`, bound `?` params)
                                                         │      ├──► BigQuery MCP (`execute_sql_readonly` + `dryRun` byte cap)
                                                         │      ├──► PostgreSQL (`default_transaction_read_only=on`, `%s` params)
                                                         │      └──► Gemini API (default LLM) | Ollama / OpenAI-compat | `none`
```

## Modules (`src/semlayer/`)
| Module | Responsibility |
|---|---|
| `core` | Pydantic v2 models (`Metric`, `Entity`, `Edge`, `Rule`), state machine (`draft -> certified <-> suspended -> deprecated`), `Config` + `.env` loader, structured Cloud Logging JSON (`emit_cloud_log`), LLM client (`gemini`, `ollama`, `openai`, `none`) with pacing & 429 `Retry-After` backoff |
| `warehouse` | `Warehouse` protocol, `DuckDBWarehouse` (bound params), `BigQueryMCP` (`execute_sql_readonly`, `sqlglot` AST literal binding, `dryRun` byte cap, `JOBS_BY_PROJECT` & Dataplex policy-tag readers), `PostgresWarehouse` (`sqlglot` Postgres translation, `ANY(%s)`, read-only session & `statement_timeout`, `pg_stat_statements` reader) |
| `ingest` | Schema snapshot, local JSONL/SQL or BigQuery `JOBS_BY_PROJECT` or PostgreSQL `pg_stat_statements` query logs, Dataplex policy-tag snapshot, `dbt` `manifest.json` docs, and `dbt_semantic.py` (`semantic_manifest.json` MetricFlow importer) |
| `lineage` | `sqlglot` column-level lineage extraction |
| `draft` | Query-log aggregation (`draft_metrics`) and schema-only cold-start bootstrapping (`draft_schema_metrics`); evidence, owner suggestion, and optional LLM wording |
| `conflicts` | Structural variant clusters (same concept, different SQL logic) and duplicate logic under distinct aliases; `split` and `pick` resolvers |
| `registry` | Git-friendly YAML source of truth, rebuildable SQLite + FTS5 BM25 index (`reindex`), audit log (`audit.jsonl`), pending revisions (`_pending/`), optional git auto-commit |
| `compiler` | `QuerySpec` -> `sqlglot` AST (`SimpleCompiler`): `simple`, `ratio`, `derived`, and multi-metric CTE (`FULL OUTER JOIN ... IS NOT DISTINCT FROM`) compilation, safe M:1 joins, time grains/ranges, typed filter operators |
| `graph` | Entity/edge drafting from FK naming, shortest safe `many_to_one`/`one_to_one` join resolution (refusing `one_to_many` fan-out), multi-hop `traverse_graph` |
| `policy` | Default-deny rule evaluation (`certified` rules only, `deny` beats `allow`), `row_filter` AST predicate validation, sensitive/Dataplex `deny_dims` suggestions, historical policy replay |
| `monitor` | Schema/pattern/value drift detection, automatic pending revisions, `canary` `LIMIT 0` health probing (`State.suspended`), demand/gap feedback & BigQuery Materialized View DDL advisor |
| `serve` | `Service` (the single governed data path), `mcp_server` (`stdio` + Streamable HTTP `/mcp`), `auth` (stdlib HS256 JWT + gateway header `ContextVar` role binding + `/healthz`), `web` (FastAPI JSON API + Ryoku HTMX Governance Console) |
| `adk` | Optional Google ADK helpers: `create_adk_mcp_toolset` (Streamable HTTP + stdio) and `make_role_binding_callback` (`before_tool_callback` enforcing verified session-state roles) |
| `cli`, `evaluate`, `demo` | `semlayer` / `arth-semlayer` CLI entry points; reproducible evaluation harness (`oracle`, `layer`, `baseline`, `baseline-hints`) |

## Data Model
- **Metric:** `name`, `metric_type` (`simple` | `ratio` | `derived`), `concept`, `table`, `agg`, `column`, `numerator`/`denominator` or restricted arithmetic `formula`, `filters`, `dimensions`, `time_dimension`/`time_dimensions`, `synonyms`, `entity` + `entity_key`, `owner`, `version`, `state`, `evidence`
- **Entity / Edge:** table-backed `Entity` (`key` column); `Edge` `src.src_key = dst.dst_key` with `rel` name and `cardinality` (`one_to_many` | `many_to_one` | `one_to_one` | `many_to_many`)
- **Rule:** `role`, `metric` (or `*`), `effect` (`allow` | `deny`), `row_filter`, `deny_dims`
- **States:** `draft -> certified <-> suspended -> deprecated`; edits to certified definitions stage under `_pending/` with structural diffs until re-certified (`version + 1`).

## Registry Layout
```
definitions/metrics|entities|edges|rules/<name>.yaml   # live definitions (Git-tracked)
definitions/_pending/<kind>/<name>.yaml                # revisions awaiting certification
definitions/_state/audit.jsonl                         # certification/suspension audit trail
definitions/_state/{index.db,usage.jsonl,ingest.json}  # local rebuildable state (git-ignored)
```

## Security & Governance Invariants
1. Agents see **certified** definitions only; `draft`, `_pending`, `suspended`, and `deprecated` definitions are never served.
2. Every metric response returns `metric` (or `metrics`), `version`, `owner`, `definition`, and compiled `sql`.
3. Default-deny RBAC is checked on every query and on every transitive dependency of `ratio`/`derived` metrics. When `bound_role` (`--role`) or per-request HTTP auth (`--jwt-secret` / `--role-header`) is active, caller-supplied `as_role` is rejected.
4. Dimensions and filters are restricted to certified dimensions and unique shortest `many_to_one`/`one_to_one` entity joins (`one_to_many` fan-out joins are refused). Values use bound parameters on DuckDB/PostgreSQL and validated `sqlglot` AST literals on BigQuery MCP.
5. `traverse_graph` requires an unrestricted allow-all role and restricts filters to certified dimensions minus `deny_dims`.
6. Heuristics, importers (`init`, `import-dbt`), and LLMs only propose `draft`s; humans certify (`demo` is the explicitly labelled exception).
7. YAML files on disk are the single source of truth; `index.db` (SQLite + FTS5) is disposable and rebuildable via `semlayer reindex`.
8. Eval runs never pollute `usage.jsonl`, strip sensitive column values from prompts, and abort immediately on LLM transport/quota errors.

## MCP Tool Surface (9 Tools — Zero Raw SQL)
`list_metrics(limit, offset)`, `search_metrics(query, k)`, `describe_metric(name)`, `query_metric(metric, as_role, dims, filters, entity_keys, time_grain, time_range, order_by, limit)`, `query_metrics(metrics, ...)`, `describe_graph()`, `traverse_graph(start, path, as_role, filters)`, `report_gap(question, as_role, reason)`, `report_issue(metric, note, as_role)`.
