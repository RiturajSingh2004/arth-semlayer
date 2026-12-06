# Onboarding & dbt MetricFlow Integration

`arth-semlayer` supports three ways to populate your semantic registry (`definitions/`). Regardless of how definitions enter the registry, **every generated or imported item starts in `State.draft`** and is invisible to agents until a human certifies it with an explicit `owner`.

---

## Path A: Instant Schema Bootstrap (`semlayer init --introspect`)

Best when starting on a database with **no historical query log** and **no existing dbt semantic models**.

```bash
# Local DuckDB
uv run semlayer init --warehouse duckdb --db path/to/warehouse.duckdb \
  --roles finance,analyst --introspect

# PostgreSQL
SEMLAYER_PG_DSN="postgresql://readonly@localhost:5432/analytics" \
  uv run semlayer init --warehouse postgres --pg-schema public \
  --roles finance,analyst --introspect

# BigQuery MCP
SEMLAYER_BQ_PROJECT="my-gcp-project" \
  uv run semlayer init --warehouse bigquery --bq-dataset analytics \
  --roles finance,analyst --introspect
```

What `init --introspect` creates (all in `State.draft`):
1. `semlayer.yaml` tailored to your chosen warehouse (pass `--force` to overwrite an existing config, or `--no-config` to keep yours).
2. **`Entity` & `Edge` drafts** inferred from primary/foreign-key naming (`id`, `<entity>_id`).
3. **Starter `Metric` drafts**: `<table>_count` (`COUNT(*)`) plus `<table>_<col>_sum` for numeric measure columns (`amount`, `revenue`, `total`, `price`, `cost`, `quantity`, etc.), automatically excluding sensitive/PII columns from dimensions.
4. **Sensitive-column `Rule` drafts** (`<role>_restrict_sensitive` with `deny_dims`) combining naming heuristics (`email`, `ssn`, `phone`, `salary`, etc.) and BigQuery Dataplex policy tags.

---

## Path B: Import Existing dbt MetricFlow Models (`semlayer import-dbt`)

Best for teams that already have a dbt project producing `target/semantic_manifest.json` (`dbt parse` or `dbt compile`).

```bash
uv run semlayer import-dbt path/to/dbt_project/target/semantic_manifest.json
```

### What `import-dbt` Translates
- **`semantic_models[*].entities`**:
  - `type: primary` → `Entity` draft (deduplicated across split semantic models sharing the same primary entity).
  - `type: foreign` → `Edge` draft (`cardinality: one_to_many` from primary entity to foreign table, powering safe reverse `many_to_one` `<Entity>.<dim>` joins!).
- **`semantic_models[*].dimensions`**:
  - `type: categorical` → `dimensions`
  - `type: time` + `defaults.agg_time_dimension` → `time_dimension` & `time_dimensions`
- **`semantic_models[*].measures`**:
  - Supports `sum`, `count`, `count_distinct`, `average`/`avg`, `min`, `max`.
  - Honors dbt's `create_metric: true` measure shorthand automatically.
- **`metrics`**:
  - `type: simple` → `Metric(metric_type="simple")`, preserving plain SQL `where_sql_template` filters.
  - `type: ratio` → `Metric(metric_type="ratio")`, auto-creating backing measure metrics when a ratio points directly at raw measures.
  - `type: derived` → `Metric(metric_type="derived")`, rewriting dbt input metric `alias`es into canonical metric names via Python AST validation.
  - Unsupported metric types (e.g., `cumulative`, `conversion`) are skipped cleanly with a summary line rather than failing the import.

---

## Path C: Query-Log Mining & Conflict Resolution (`ingest` → `draft` → `conflicts`)

Best when analysts/dashboards already run ad-hoc SQL against your warehouse and you want to discover real metric usage and conflicting definitions (e.g., two teams defining `revenue` differently):

```bash
# 1. Ingest schema + historical SELECT queries (from JSONL/SQL, BigQuery jobs, or Postgres pg_stat_statements)
uv run semlayer ingest

# 2. Draft metrics, entity graph, and PII restriction rules
uv run semlayer draft --roles finance,eu_analyst

# 3. Inspect ranked review queue and resolve duplicate/conflicting metric formulas
uv run semlayer review
uv run semlayer conflicts

# 4. Add default-deny access rules and certify definitions with explicit owners
uv run semlayer rule-add finance_all --role finance
uv run semlayer certify finance_all --kind rule --owner security-team
uv run semlayer certify revenue --owner finance-team

# 5. Run zero-row health probe before serving
uv run semlayer canary
```
