# GEMINI.md

ARTH: SemLayer (`arth-semlayer`) is a certification-gated semantic layer MCP server supporting DuckDB, Google BigQuery MCP, and read-only PostgreSQL, with Gemini API (via AI Studio) as default LLM and local Ollama/OpenAI-compatible options. Read `ARCHITECTURE.md`, `ADR.md`, and `SECURITY.md` before changing behaviour.

## Rules
- Keep code minimal, explicit, and idiomatic; no speculative abstractions.
- Python `>=3.11` (3.11, 3.12, 3.13 — avoid Python 3.12-only syntax like backslashes inside `{...}` in f-strings), `uv`, `ruff`, `pytest`, Pydantic v2, `sqlglot`.
- Only free, open-source dependencies (`ADR-009`). Optional extras: `gcp` (`google-auth`), `postgres` (`psycopg[binary]`), `adk` (`google-adk`). Ask before adding core dependencies.
- Never serve `draft`, `_pending`, `suspended`, or `deprecated` definitions to agents (Invariant 1).
- Never expose a raw-SQL tool to agents; `BigQueryMCP` calls only `execute_sql_readonly` with `sqlglot` AST literal binding (`ADR-026..028`), and `PostgresWarehouse` enforces single-`SELECT` AST validation + `default_transaction_read_only=on` (`ADR-040`).
- Never trust caller-supplied `as_role` when `bound_role` or Streamable HTTP auth (`--jwt-secret` / `--role-header`) is active (`ADR-031`, `ADR-039`).
- Never read or print `.env` / secret values into logs or chat; strip sensitive column values (`policy.SENSITIVE`) from eval prompts (`ADR-029`).
- Every behaviour change needs unit/integration tests; run `uv run ruff check src tests scripts eval examples` and `uv run pytest -q` before finishing.
- CI must pass offline with zero API keys and zero cloud credentials (`SEMLAYER_LLM_PROVIDER=none`).
- Record new architectural decisions in `ADR.md` as numbered entries (`ADR-043+`); amend rather than rewriting history.

## Commands
```bash
uv sync --extra all
uv run ruff check src tests scripts eval examples
NO_PROXY=127.0.0.1,localhost uv run pytest -q
uv run semlayer demo --no-llm
uv run semlayer eval --oracle
uv run semlayer init --warehouse duckdb --introspect
uv run semlayer import-dbt path/to/semantic_manifest.json
uv run semlayer serve --transport http --port 8000
uv run python scripts/mcp_check.py
```

## Extension Points
- `Warehouse` protocol (`src/semlayer/warehouse/`): `DuckDBWarehouse`, `BigQueryMCP`, `PostgresWarehouse`.
- `Compiler` protocol (`src/semlayer/compiler/`): `SimpleCompiler`.
- `LLM` protocol (`src/semlayer/core/llm.py`): `gemini` (default), `ollama`, `openai`, `none`.
- Agent helpers (`src/semlayer/adk.py`, `examples/integrations/`): Google ADK `McpToolset` & `before_tool_callback` role binding.
