# ADR

Format: Context / Decision / Consequences.

## ADR-001: Single Python package with subpackages (amended)
- Context: first plan was a uv workspace of one package per module; that adds packaging overhead with no benefit at this size.
- Decision: one package, `src/semlayer/<module>`; modules stay import-isolated by convention (no cycles).
- Consequences: simple build and tests; split into workspace packages later if a module needs its own release cycle.

## ADR-002: Minimal built-in compiler behind a `Compiler` protocol (amended)
- Context: wrapping MetricFlow needs a dbt project and heavy dependencies; the metrics we draft are single-table aggregates.
- Decision: ship `SimpleCompiler` (single table, filters, dimensions, entity keys); keep the protocol so MetricFlow or Cube can replace it.
- Consequences: no joins in metrics yet; compiler is small enough to audit.

## ADR-003: YAML registry with SQLite index
- Decision: YAML files are the source of truth (diffable, Git-committable via `--commit`); SQLite index is rebuildable; audit log is append-only JSONL.
- Consequences: free audit trail and PR-based review; concurrent writers should go through Git.

## ADR-004: MCP is the only agent interface; certified-only serving
- Decision: agents reach data only through `Service`/MCP; no SQL tool exists.
- Consequences: coverage gaps must abstain and call `report_gap`.

## ADR-005: Graph as foreign-key tables, no graph database
- Decision: entities map to tables; edges are key equalities inferred from `<x>_id` naming; traversal compiles to joins with bound parameters.
- Consequences: no server to run; naming-convention inference needs human certification.

## ADR-006: Provider-agnostic LLM, optional
- Decision: `LLM` protocol with Ollama backend; drafting works with no LLM (heuristics). The LLM only words descriptions/explanations.
- Consequences: weaker local models cannot corrupt logic; wording quality varies.

## ADR-007: Policy is human-authored, default deny
- Decision: only certified rules apply; deny beats allow; `row_filter` must be a plain predicate; suggestions are limited to dimension restrictions on sensitive columns and are never grants.
- Consequences: slower coverage, safer defaults; replay tests before certifying.

## ADR-008: SKILL.md is guidance only
- Decision: enforcement lives in the server, not in prose.

## ADR-009: Everything free and local; Apache-2.0
- Decision: open-source dependencies only; Docker Compose for local deploy.

## ADR-010: One FastAPI app for API and review UI
- Decision: JSON API plus HTMX review UI, no CSS framework; forms work without JavaScript (HTMX loads from a CDN).
- Consequences: basic look; PR-based review also works.

## ADR-011: Graph and policy were phase-gated
- Decision: built after metrics and eval; eval keeps multi-hop questions to justify the graph.

## ADR-012: Metric scope is single-table aggregates
- Decision: draft only `count`, `count distinct`, `sum`, `avg`, `min`, `max` over one table; queries with joins/subqueries are skipped and counted.
- Consequences: honest coverage numbers; joins are the main follow-up.

## ADR-013: Structural conflict detection, no embeddings (v1)
- Decision: cluster by concept name (query alias) and compare logic (table, expression, filters); also flag identical logic under different names.
- Consequences: no ML dependency; misses semantically similar metrics with different aliases.

## ADR-014: Graph traversal requires an allow-all role
- Context: traversal returns row-level keys that row filters would not cover.
- Decision: `traverse_graph` needs an allow rule on metric `*` with no row filter and no deny rule.
- Consequences: restricted roles cannot traverse; revisit with per-entity policy.

## ADR-015: `demo` auto-certifies
- Decision: the demo command certifies everything so the eval can run unattended; it prints a warning and is not the production path.


## ADR-016: Dimensions pinned by an equality filter are not grouped
- Context: models often grouped by the dimension they also filtered on, adding a constant column and failing shape comparison.
- Decision: the compiler drops a dimension from GROUP BY when it has an equality filter.
- Consequences: same totals however the call is phrased; does not fix unrequested groupings on other dimensions.

## ADR-017: Graph filters limited to certified dimensions; `describe_graph`
- Context: an agent could not discover relationship names, and `traverse_graph` accepted filters on any column (probing risk, e.g. email).
- Decision: `describe_graph` lists entities, filterable columns and relationship names; graph filters must be certified dimensions of metrics on that table and not denied to the role.
- Consequences: metadata only is exposed; filtering on uncertified columns is refused.

## ADR-018: Eval policy
- Decision: temperature 0; eval traffic is not logged; a held-out set is used once per prompt version; the eval is re-run after any description, rule or metric change.
- Consequences: results are deterministic for identical inputs, so repeated runs are not independent samples. Routing is sensitive to catalog text.

## ADR-019: Gap reports are clustered
- Context: agents wrote explanations into the question field, fragmenting counts.
- Decision: `report_gap(question, as_role, reason)` takes the question verbatim; the feedback summary clusters notes by first sentence and word overlap.
- Consequences: counts are approximate; similar-worded questions may merge.

## ADR-020: LLM client behaviour
- Decision: Ollama client retries transient 5xx and connection errors; routing prompts request JSON format; GPU layers come from `SEMLAYER_NUM_GPU`.
- Consequences: transient server errors no longer count as model failures.

## ADR-021: Rules are created as drafts through the CLI
- Decision: `rule-add` creates a draft rule (validated); `certify --kind rule` activates it; `reindex` rebuilds the index after manual file edits.
- Consequences: no manual YAML needed; a draft rule grants nothing.


## ADR-022: LLM on by default, provider-agnostic
- Context: semlayer is meant to run alongside LLMs; Ollama is the most common local engine, but users run others.
- Decision: the LLM is on by default (Ollama, `qwen3.5:9b`). `llm_provider: openai` covers any OpenAI-compatible server. Environment variables and `--no-llm` override the config. Drafting falls back to heuristic descriptions after the first connection failure; eval fails fast with a clear message.
- Consequences: a fresh checkout works without any LLM installed; CI sets `SEMLAYER_LLM_PROVIDER=none`; only the Ollama path has been exercised against a real server.

## ADR-023: `semlayer demo` protects existing registries
- Context: `demo` previously called `shutil.rmtree` on the entire registry root, silently destroying any real definitions a user had certified there, and also removing `.gitkeep` (causing a spurious git diff). The wipe also happened *after* the demo database was rebuilt, so the database could be replaced even if the wipe later failed.
- Decision: `demo` now calls `_reset_registry(root, force)` as its **first** action (before touching the database). The function refuses with a clear `SystemExit` if the registry contains YAML definitions that demo did not create (detected by the absence of `definitions/_state/demo.marker`). The guard can be overridden with `--force`. The wipe removes only the known subdirectories (`metrics/`, `entities/`, `edges/`, `rules/`, `_pending/`, `_state/`) and leaves `.gitkeep` and any other files in place. The marker is re-created after each successful run so that subsequent `demo` runs pass the check automatically.
- Consequences: running `demo` twice in a row is safe and idempotent; a user who has certified real definitions will get a clear error rather than silent data loss; `--force` is available when you genuinely want to wipe and restart; `.gitkeep` is preserved so git stays clean.

## ADR-024: Gemini API is the default LLM; local models stay as secondary options (amends ADR-009 and ADR-022)
- Context: local inference needs a large model download and suitable hardware. The Gemini API (AI Studio key) exposes an OpenAI-compatible endpoint (`https://generativelanguage.googleapis.com/v1beta/openai`) that works without adding an LLM SDK, independent of which GCP project hosts BigQuery.
- Decision: default to `llm_provider: gemini`, `llm_model: gemini-3.5-flash-lite`, key from `GEMINI_API_KEY` (loaded from environment or `.env`), with configurable `llm_max_tokens` (default 512) and `llm_reasoning_effort` (default `low`) so thinking tokens do not starve output. Keep `ollama` and `openai` as secondary local-model options, plus `none`. Reuse `OpenAICompatLLM`; add no LLM SDK. The LLM still only words descriptions and runs eval arms.
- Verified findings (Phase 7/8): `gemini-3.5-flash-lite` accepts `response_format: {"type": "json_object"}` and `reasoning_effort: "low"` together; `max_tokens: 512` produced zero empty replies across `demo` and all eval sets; pacing at `15 RPM` (`4.0s/request`) completed 200+ consecutive calls with zero `HTTP 429` errors.
- Consequences: setup needs an AI Studio `GEMINI_API_KEY` and network access; catalog text, filters and non-sensitive dimension values leave the machine, so sensitive column values are stripped from eval prompts and local `ollama`/`openai` remain for private data. Without a key, drafting falls back to heuristics and LLM eval stops with a clear message.

## ADR-025: Target GCP project and zero-surprise cost posture (amends ADR-009)
- Context: free allowances on a personal billing-enabled project can be exceeded and charged; lab-provisioned GCP projects (such as `geminisprints26blr-3913` under `devstar3913@gcplab.me`) or unbilled BigQuery sandboxes bound spend without linking a personal billing account.
- Decision: link no personal billing account; target GCP project `geminisprints26blr-3913` (overridable in `semlayer.yaml` or `SEMLAYER_BQ_PROJECT`). Run `semlayer` and its MCP server locally over stdio and keep the usage log as a local file (no Cloud Run, Artifact Registry, Secret Manager or Firestore).
- Verified findings (Phase 7): on lab project `geminisprints26blr-3913`, `devstar3913@gcplab.me` holds `roles/bigquery.admin` and `roles/editor` while `resourcemanager.projectIamAdmin` (`setIamPolicy`) is restricted to lab organisers; ADC (`gcloud auth login --update-adc`) + `bq load` (`scripts/bq_seed.py`) works directly, while user-owned projects can additionally bind a dedicated read-only service account (`bq_service_account`).
- Consequences: zero cloud hosting infrastructure to manage; exceeding lab or sandbox quotas fails closed instead of incurring personal charges; sandbox tables (if used on an unbilled project) can be re-seeded via `scripts/bq_seed.py`.

## ADR-026: BigQuery through Google's managed MCP server (extends ADR-004)
- Context: the goal is to integrate GCP through MCP. Alternatives: the native BigQuery client (query parameters, byte cap, no MCP on the warehouse side) and self-hosted MCP Toolbox (fixed tool templates fit dynamically compiled SQL poorly).
- Decision: `semlayer` is an MCP client of `https://bigquery.googleapis.com/mcp` (Streamable HTTP with `x-goog-user-project`) and calls only `execute_sql_readonly`. Agents connect to `semlayer` only, never to the BigQuery MCP server. Authenticate via Google ADC (refreshed via a stdlib `urllib.request` `google.auth.transport.Request` adapter so `requests` is not needed) or optional service-account impersonation (`bq_service_account`). DuckDB remains the default local warehouse; BigQuery is selected via `warehouse: bigquery` in config. `google-auth` goes in an optional `gcp` dependency group.
- Verified findings (Phase 7/10): `https://bigquery.googleapis.com/mcp` exposes 9 tools (`list_dataset_ids`, `get_dataset_info`, `list_table_ids`, `get_table_info`, `execute_sql_readonly`, `execute_sql`, `get_query_results`, `cancel_job`, `get_job`). `execute_sql_readonly` requires `projectId` and `query`, natively accepts `dryRun` (`boolean`) and `timeoutMs` (default `20000`), returns JSON in `content[0].text` (`schema.fields`, `totalRows`, `rows: [{"f": [{"v": ...}]}]`, `jobComplete`, `totalBytesProcessed`), and rejects DML/DDL with `"MCP execute_sql_readonly tool allows only SELECT statements."`.
- Consequences: certification and policy still apply to every query. Anyone holding their own BigQuery credentials can bypass `semlayer`, so agents must not be given any.

## ADR-027: Rendered literals and BigQuery SQL dialect via sqlglot (exception to the bound-parameter control)
- Context: `execute_sql_readonly` has no bound query-parameter input, and BigQuery GoogleSQL differs from DuckDB on table qualification (`project.dataset.table`), date arithmetic (`DATE_SUB(CURRENT_DATE, INTERVAL 30 DAY)` vs `CURRENT_DATE - 30`), and array membership (`IN UNNEST([...])` vs `list_contains(?, col)`).
- Decision: behind a `Warehouse` protocol (`query`, `schema`, `dialect`), `BigQueryMCP` parses DuckDB-authored SQL with `sqlglot`, rejects multi-statement/non-`SELECT` queries and null bytes, substitutes `?` placeholders on the AST with typed `sqlglot` literal nodes (allowed: string, int, finite float, bool, null, `datetime.date`, and flat lists of scalars; empty entity-key lists compile to `FALSE` to avoid untyped `UNNEST([])`), rewrites `CURRENT_DATE +/- N` to `DATE_SUB`/`DATE_ADD`, qualifies unqualified table references with `` `project.dataset.table` ``, and verifies the rendered SQL re-parses as a single `SELECT`. DuckDB keeps bound parameters.
- Consequences: injection safety on BigQuery relies on `sqlglot` AST literal rendering plus identifier validation, hostile-input tests, pinned `uv.lock`, and `execute_sql_readonly` + read-only IAM roles.

## ADR-028: Query safeguards on BigQuery MCP
- Context: Google's remote `execute_sql_readonly` MCP tool caps responses at 3,000 rows, defaults to a 20s wait (`timeoutMs`), and underlying BigQuery jobs can report errors, truncation (`pageToken` / `totalRows > len(rows)`), or `jobComplete: false`.
- Decision: inspect the `execute_sql_readonly` tool schema via `list_tools`; run a dry-run first via `execute_sql_readonly(..., dryRun=True)` (falling back to BigQuery's `jobs.query` REST `dryRun=true` if an alternative MCP server omits `dryRun`) and refuse above `bq_max_bytes`. Refuse if `jobComplete` is false, errors are present, or results are truncated (`pageToken` present or `totalRows` exceeds returned rows). Convert result cell strings using the returned BigQuery field types.
- Consequences: two round-trips per query when dry-run is enabled (`bq_max_bytes > 0`); oversized scans and partial/truncated traversals fail closed rather than returning silent partial results.

## ADR-029: Rate-limit backoff and eval integrity (amends ADR-020)
- Context: `_send` previously retried only 5xx and connection errors, so HTTP 429 raised immediately (`HTTPError` is an `OSError`). Drafting then disabled the LLM for the rest of the run, and `evaluate.py` caught `OSError` as `"error"`, which scored as a pass on `expect: refuse` questions.
- Decision: pace requests (`llm_rpm`), retry HTTP 429 with `Retry-After` (or exponential backoff), and abort an `eval` run immediately on any LLM transport or quota error without reporting a score. Strip values of sensitive columns (`policy.SENSITIVE`) from both `layer` and `baseline-hints` eval prompts.
- Consequences: slower runs under tight rate limits; an exhausted quota stops cleanly instead of inflating abstention scores.

## ADR-030: Technical dark-theme Governance Console in `serve/web.py` (extends ADR-010)
- Context: the minimal unstyled HTML table in `web.py` required switching back to the CLI to resolve conflicts (`pick`/`split`), inspect dialect SQL, view policy rules/edges/audit logs, or test governed `query_metric`/`traverse_graph` calls.
- Decision: keep zero CSS frameworks and zero frontend build steps (`ADR-010`), embedding a single Ryoku-inspired dark carbon & burnt-orange stylesheet (`#0d0c0b` / `#e8652b`), `Ctrl+K` live filter, conflict resolution endpoints (`/conflicts/pick`, `/conflicts/split`), dialect SQL previews (DuckDB & BigQuery `sqlglot` AST), entity/policy/feedback/audit inspectors, and an HTMX governed query/graph runner (`/ui/query`, `/ui/traverse` calling `Service` only).
- Consequences: reviewers can complete the full draft → conflict resolution → certification → governed test loop in the browser while preserving all no-JS form fallbacks and security invariants.

## ADR-031: Bound role (`serve --role`), resource caps, and `suspended` canary health
- Context: caller-asserted `as_role` is vulnerable to prompt injection when an untrusted agent calls MCP directly; unbounded group counts or `IN` lists can overload the warehouse; and a certified metric whose source column drops fails on every user query until a human acts.
- Decision: add `bound_role` (`semlayer serve --role` / `SEMLAYER_BOUND_ROLE`): when set, `Service` enforces the bound role and rejects any non-empty caller-supplied `as_role` (`strict` role binding). Enforce configurable `max_rows`, `max_groups`, and `max_filter_list` caps. Add `State.suspended` (`certified <-> suspended`, `suspended -> deprecated`, never served to agents) with `suspend_reason`, plus `semlayer canary` (`--dry-run`) to probe certified metrics with zero-row `LIMIT 0` queries and suspend broken definitions automatically (cascading to dependent derived/ratio metrics).
- Consequences: prompt injection cannot escalate roles on a role-bound MCP server; broken definitions fail closed into `suspended` with an audited reason instead of failing live queries.

## ADR-032: Structured `QuerySpec`, `sqlglot` AST compiler, time grains/ranges, and filter operators
- Context: v1 compiled single-table SQL via string formatting with equality-only filters and no time grains, relative time ranges, ordering, or top-N limits.
- Decision: introduce `QuerySpec` and refactor `SimpleCompiler` to build `sqlglot` ASTs per dialect (`duckdb`, `bigquery`). Support `time_dimension` / `time_dimensions` with grains `day`, `week` (ISO Monday), `month`, `quarter`, `year`; half-open `[start, end)` and relative time ranges (`last_N_days`, `this_month`, `last_month`, `this_quarter`, `last_quarter`, `this_year`, `last_year`) against an injectable clock and configured timezone (default `UTC`); parameterised filter operators (`eq`, `ne`, `in`, `gt`, `gte`, `lt`, `lte`, `between`, `is_null`, gated by dimension type); and validated `order_by` / `limit`. Existing v1 `query_metric` arguments continue to work unchanged.
- Consequences: richer analytical queries across DuckDB and BigQuery MCP with dialect-correct time truncation and AST-level injection safety.

## ADR-033: `ratio` and `derived` metrics, multi-metric CTEs, and dependency tracking
- Context: LLMs routinely miscompute ratios (averaging averages, dividing by zero, or cross-multiplying joined tables).
- Decision: add `metric_type` (`simple` default, `ratio` with `numerator`/`denominator`, and `derived` with a restricted arithmetic AST formula over certified metric identifiers and numeric constants, never raw SQL). Division always wraps denominators in `NULLIF(..., 0)`. `query_metrics` (and `query_metric` on `ratio`/`derived` metrics) compiles each input `simple` metric in its own CTE at the requested grain, enforces RBAC and `row_filter`/`deny_dims` on every referenced metric, and joins CTEs via null-safe `FULL OUTER JOIN ... ON IS NOT DISTINCT FROM`. Certifying a `ratio`/`derived` metric requires certified inputs; cycles are rejected; deprecating/suspending an input blocks or cascades to dependents.
- Consequences: multi-metric queries and ratios never suffer fan-out multiplication or unauthorized indirect metric reads.

## ADR-034: Many-to-one dimension joins across certified edges with fan-out refusal
- Decision: add `cardinality` (`one_to_many`, `many_to_one`, `one_to_one`, `many_to_many`) on `Edge` (`draft_graph` defaults PK->FK `src -> dst` edges to `one_to_many`, making reverse `dst -> src` traversal `many_to_one`). `query_metric` / `query_metrics` allow slicing and filtering by `<Entity>.<dim>` along unique shortest certified `many_to_one` / `one_to_one` paths, checking target dimension certification and caller `deny_dims`. `one_to_many` and `many_to_many` paths (and ambiguous equal-length paths) are refused with a clear fan-out explanation.
- Consequences: totals across joined groups preserve the overall metric total by construction; `traverse_graph` remains available for entity-set filtering across `one_to_many` edges.

## ADR-035: Catalog retrieval via SQLite FTS5 (`search_metrics`) and paginated `list_metrics`
- Decision: add `synonyms: list[str]` on `Metric`, index certified metrics in a SQLite FTS5 virtual table (`metrics_fts`) inside `Registry`, expose `search_metrics(query, k)` ranked by BM25 with punctuation-safe prefix tokenisation, and add optional `limit`/`offset` pagination to `list_metrics`. Zero embedding or external vector dependencies required.
- Consequences: fast offline metric discovery for large catalogs without bloating agent context windows.

## ADR-036: BigQuery `INFORMATION_SCHEMA.JOBS` ingestion and Dataplex Policy Tag `deny_dims`
- Context: on GCP, BigQuery already logs historical `SELECT` queries in `INFORMATION_SCHEMA.JOBS_BY_PROJECT` and tags sensitive columns via Dataplex / Data Catalog policy tags in `INFORMATION_SCHEMA.COLUMN_FIELD_PATHS`.
- Decision: extend `BigQueryMCP` (still invoking **only** `execute_sql_readonly`) with `recent_queries(limit, days)` over `` `{project}`.`{location}`.INFORMATION_SCHEMA.JOBS_BY_PROJECT `` (stripping email domains from `user_email` for privacy and normalising qualified dataset table names for `draft_metrics`) and `policy_tagged_columns()` over `` `{project}`.`{dataset}`.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS ``. `semlayer ingest --from-bq-jobs` ingests BigQuery job history without a local JSONL file, and `suggest_rules` merges Dataplex policy-tagged columns with `policy.SENSITIVE` into drafted `deny_dims` rules.
- Consequences: zero-export onboarding and automatic PII column restriction drafting on BigQuery with zero extra dependencies.

## ADR-037: Cloud Run deployment, Secret Manager, Cloud Scheduler canary, and Cloud Logging JSON
- Decision: add `log_json` (`--log-json` / `SEMLAYER_LOG_JSON=1`) emitting single-line Google Cloud Logging structured JSON (`severity`, `message`, `component`, `event`) to `sys.stderr` (never `sys.stdout`, preserving stdio MCP JSON-RPC framing and CLI JSON outputs). Ship a non-root root `Dockerfile` and `deploy/cloudrun/` recipes for Cloud Run IAM-protected Governance Console (`--no-allow-unauthenticated`), Secret Manager `GEMINI_API_KEY` injection, and scheduled Cloud Run Job `semlayer canary`.
- Consequences: stateless Cloud Run services emit structured audit/refusal/suspension telemetry directly into Cloud Logging & Cloud Monitoring with zero extra Python packages.

## ADR-038: BigQuery Materialized View DDL advisor (`semlayer feedback --recommend-mv`)
- Decision: inspect high-demand certified `simple` metrics from `feedback_summary` and generate human-reviewable BigQuery `CREATE MATERIALIZED VIEW IF NOT EXISTS` DDL (flagging `count_distinct` metrics that BigQuery incremental MVs restrict). Never execute DDL automatically.
- Consequences: operators get copy-paste BigQuery cost/latency optimisations for hot certified metrics while keeping the runtime strictly read-only.

## ADR-039: Streamable HTTP MCP transport and per-request server-bound role authentication (`v0.2.0`)
- Context: `stdio` MCP (`ADR-031`) binds a single static role per process (`--role`), which works for desktop clients but cannot serve multi-user cloud deployments (Cloud Run, Kubernetes, remote TypeScript/Python agents) without trusting caller-supplied `as_role`.
- Decision: add `semlayer serve --transport http` (`src/semlayer/serve/auth.py`, `build_http_app`) wrapping the MCP SDK's `streamable_http_app` (`/mcp`, stateless JSON mode by default) in a zero-dependency ASGI 3.0 middleware (`RoleBindingASGIApp`) with `/healthz` readiness probing. Authenticate requests via either stdlib `HS256` Bearer JWTs (`--jwt-secret`, requiring `alg == "HS256"` and `exp` by default, rejecting `alg: none` and boolean temporal claims, supporting nested `--jwt-role-claim`, `iss`, `aud`) or gateway-authenticated headers (`--role-header` with optional constant-time `--gateway-secret`, GCP IAP `accounts.google.com:` prefix stripping, and `role_map`). Bind the verified role into a per-request `contextvars.ContextVar` read by `Service._resolve_role`, rejecting any caller-supplied `as_role` and returning HTTP `401` on invalid/missing credentials. Support explicit Host allowlists (`--allowed-hosts`) via `TransportSecuritySettings`.
- Consequences: remote multi-tenant agents cannot spoof or escalate roles via prompt injection; horizontal stateless replicas work out of the box with zero extra crypto dependencies.

## ADR-040: Read-only PostgreSQL warehouse adapter (`v0.2.0`)
- Context: teams running analytical workloads on PostgreSQL (or read replicas / AlloyDB / Cloud SQL / RDS) need the same certification-gated MCP layer without BigQuery or local DuckDB files.
- Decision: add `PostgresWarehouse` (`src/semlayer/warehouse/postgres.py`, optional extra `arth-semlayer[postgres]` using `psycopg` v3 or `psycopg2`). `translate_sql_to_postgres` parses compiled DuckDB SQL via `sqlglot`, enforces a single-`SELECT` AST gate, rewrites `list_contains(?, col)` to `col = ANY(%s)` (or `FALSE` when empty) and `DATE_TRUNC` to PostgreSQL syntax, qualifies tables to a validated `pg_schema`, runs a post-parse `read="postgres"` safety check, and escapes literal `%` before emitting DB-API `%s` parameters. Connections open with `-c default_transaction_read_only=on` and `-c statement_timeout=<ms>`. Add `semlayer ingest --from-pg-stats` over `pg_stat_statements` with schema-qualifier normalisation.
- Consequences: full `SimpleCompiler` parity (simple, ratio, derived, multi-metric CTEs, M:1 joins, time grains/ranges, and graph traversal) on PostgreSQL with defense-in-depth read-only enforcement.

## ADR-041: Zero-friction onboarding via `semlayer init` and `semlayer import-dbt` (`v0.2.0`)
- Context: requiring historical query logs before drafting any definition creates cold-start friction for greenfield schemas and for teams that already maintain a dbt MetricFlow semantic layer.
- Decision: add `semlayer init [--warehouse duckdb|bigquery|postgres] [--introspect]` to generate `semlayer.yaml` and optionally bootstrap `State.draft` entities, FK edges, row-count/numeric-measure metrics (`draft_schema_metrics`, excluding `policy.SENSITIVE` and Dataplex-tagged columns), and sensitive-column `deny_dims` rules directly from warehouse schema. Add `semlayer import-dbt <semantic_manifest.json>` (`src/semlayer/ingest/dbt_semantic.py`) converting dbt MetricFlow primary/foreign entities, edges, `create_metric: true` measures, and `simple`/`ratio`/`derived` metrics (including AST rewriting of derived metric input `alias`es) into `State.draft` YAML definitions.
- Consequences: sub-minute onboarding from either a bare schema or an existing dbt project while preserving Invariant 6 (all imported/bootstrapped definitions start as `draft` and require human certification).

## ADR-042: Python `>=3.11` baseline, dual CLI entrypoints, and `semlayer.adk` helper (`v0.2.0`)
- Decision: support Python `3.11`, `3.12`, and `3.13` (`requires-python = ">=3.11"`), register both `semlayer` and `arth-semlayer` console scripts so `uvx arth-semlayer serve` works directly, and provide an optional zero-import-overhead `semlayer.adk` module (`create_adk_mcp_toolset` + `make_role_binding_callback` implementing Google ADK's `before_tool_callback` to bind verified session-state roles before tool execution).
- Consequences: wider enterprise Python compatibility, zero-install `uvx` execution, and defense-in-depth client+server role binding for Google ADK agents.
