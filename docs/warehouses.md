# Warehouse Adapters (`DuckDB`, `BigQuery MCP`, `PostgreSQL`)

`arth-semlayer` compiles certified metrics into `sqlglot` ASTs and executes them against read-only warehouse backends implementing the `Warehouse` protocol (`src/semlayer/warehouse/`). Agents never receive warehouse credentials or a raw SQL tool.

| Feature | DuckDB (`duckdb`) | BigQuery MCP (`bigquery`) | PostgreSQL (`postgres`) |
|---|---|---|---|
| **Extra needed** | Built-in | `arth-semlayer[gcp]` | `arth-semlayer[postgres]` |
| **Read-only enforcement** | `duckdb.connect(..., read_only=True)` | Calls only `execute_sql_readonly` + single-`SELECT` AST check | `-c default_transaction_read_only=on` + single-`SELECT` AST check |
| **Parameter binding** | Bound `?` positional parameters | Validated `sqlglot` typed AST literals + post-parse check | DB-API `%s` positional parameters + post-parse check |
| **Cost / scan guard** | `max_rows`, `max_groups`, `max_filter_list` | BigQuery `dryRun` byte cap (`bq_max_bytes`) + row/group caps | `statement_timeout` (`pg_statement_timeout_ms`) + row/group caps |
| **Query-log ingestion** | Local `.jsonl` / `.sql` | `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (`--from-bq-jobs`) | `pg_stat_statements` (`--from-pg-stats`) |
| **Policy-tag ingestion** | Sensitivity regex (`policy.SENSITIVE`) | Dataplex policy tags (`COLUMN_FIELD_PATHS`) + regex | Sensitivity regex (`policy.SENSITIVE`) |

---

## 1. Local DuckDB (Default — Zero Cloud Credentials)

```yaml
# semlayer.yaml
warehouse: duckdb
db: examples/jaffle_shop/jaffle.duckdb
```

Override via environment: `SEMLAYER_WAREHOUSE=duckdb`.

---

## 2. Google Managed BigQuery MCP (`bigquery`)

Connects over HTTPS to Google's managed BigQuery MCP endpoint (`https://bigquery.googleapis.com/mcp`) using Application Default Credentials (ADC) or read-only service-account impersonation.

```bash
pip install "arth-semlayer[gcp]"
gcloud auth application-default login
gcloud beta services mcp enable bigquery.googleapis.com --project=YOUR_PROJECT_ID
```

```yaml
# semlayer.yaml
warehouse: bigquery
bq_project: YOUR_DATA_PROJECT_ID
bq_job_project: ""                  # optional separate billing/job project
bq_dataset: jaffle_shop
bq_location: region-us
bq_service_account: semlayer-reader@YOUR_PROJECT_ID.iam.gserviceaccount.com
bq_max_bytes: 100000000             # 100 MB dry-run scan cap (0 disables dry-run)
```

Required IAM roles on the reader principal:
- `roles/mcp.toolUser`
- `roles/bigquery.jobUser` (on `bq_job_project` or `bq_project`)
- `roles/bigquery.dataViewer` (on the target dataset)

---

## 3. Read-Only PostgreSQL (`postgres`)

Supports PostgreSQL 13+, Cloud SQL for PostgreSQL, AlloyDB, Amazon RDS/Aurora PostgreSQL, Neon, and Supabase.

```bash
pip install "arth-semlayer[postgres]"
```

### Recommended Read-Only Database Role Setup

Create a dedicated least-privilege PostgreSQL role for `arth-semlayer`:

```sql
CREATE ROLE semlayer_reader WITH LOGIN PASSWORD 'strong-random-password';
GRANT CONNECT ON DATABASE analytics TO semlayer_reader;
GRANT USAGE ON SCHEMA public TO semlayer_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO semlayer_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO semlayer_reader;
ALTER ROLE semlayer_reader SET default_transaction_read_only = on;
ALTER ROLE semlayer_reader SET statement_timeout = '15s';
```

### Configuration

```yaml
# semlayer.yaml
warehouse: postgres
pg_dsn: postgresql://semlayer_reader:strong-random-password@localhost:5432/analytics
pg_schema: public
pg_statement_timeout_ms: 15000
```

Environment overrides:
- `SEMLAYER_WAREHOUSE=postgres`
- `SEMLAYER_PG_DSN` (or `DATABASE_URL`)
- `SEMLAYER_PG_SCHEMA` (default: `public`)
- `SEMLAYER_PG_STATEMENT_TIMEOUT_MS` (default: `15000`)

### Mining Historical Queries from `pg_stat_statements`

If the `pg_stat_statements` extension is enabled on your database, ingest historical `SELECT` queries directly without exporting log files:

```bash
SEMLAYER_WAREHOUSE=postgres SEMLAYER_PG_DSN="postgresql://..." \
  uv run semlayer ingest --from-pg-stats --bq-limit 500
uv run semlayer draft --roles finance,analyst
```
