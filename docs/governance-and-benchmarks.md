# Governance Operations, Cloud Run & Benchmarks

Beyond serving certified metrics over MCP, `arth-semlayer` includes the operational loop required to keep definitions accurate, audited, and fast in production.

---

## Governance Console (`semlayer serve --web`)

Launch the built-in FastAPI + HTMX Governance Console (zero frontend build step) to review drafts, resolve metric conflicts, inspect DuckDB/BigQuery compiled SQL, and test governed queries interactively:

```bash
uv run semlayer serve --web --host 127.0.0.1 --port 8000
# Read-only public showcase mode (disables all registry mutations):
uv run semlayer serve --web --read-only --port 8000
```

Capabilities in the console:
- **Review Queue:** Ranked by historical query usage with side-by-side pending diffs and owner enforcement.
- **Conflict Resolution:** Detect structural variant clusters (e.g., two definitions of `revenue` with different filters) and resolve via `pick` or `split`.
- **Interactive Playground:** Run `query_metric`, `traverse_graph`, and `canary` probes directly through `Service` to verify RBAC denials, row filters, M:1 joins, and fan-out refusals.

---

## Automated Health & Drift Monitoring

### Canary Probes (`semlayer canary`)
Probes every certified metric with a zero-row `LIMIT 0` query against the live warehouse. If an underlying table or column breaks:
- The failing metric (and any dependent `ratio`/`derived` metrics) is automatically moved to `State.suspended` with an audited `suspend_reason` and is **immediately withheld from agents**.
- Run `semlayer canary --dry-run` in CI or schedule `semlayer canary --log-json` hourly as a Cloud Run Job.

### Schema, Pattern & Value Drift (`semlayer drift`)
- **Schema drift:** Compares the live warehouse schema against the last ingested snapshot and opens pending revisions for affected metrics.
- **Query pattern drift:** Surfaces new SQL variants appearing in recent query logs.
- **Value anomalies (`--values`):** Flags sudden metric value shifts.

### Feedback & BigQuery Materialized View Advisor (`semlayer feedback`)
Clusters verbatim agent `report_gap` questions to show what business definitions users keep asking for, and generates copy-paste BigQuery Materialized View DDL for high-demand certified metrics:

```bash
uv run semlayer feedback --recommend-mv --project YOUR_PROJECT_ID --dataset jaffle_shop
```

---

## Cloud Run & Container Deployment

The repository's root `Dockerfile` ships as a non-root container (`ghcr.io/riturajsingh2004/arth-semlayer`) supporting both serving modes via `SEMLAYER_SERVE_MODE`:

=== "Streamable HTTP MCP Server"

    ```bash
    docker run --rm -p 8080:8080 \
      -e SEMLAYER_SERVE_MODE=mcp-http \
      -e SEMLAYER_JWT_SECRET="replace-with-strong-secret" \
      ghcr.io/riturajsingh2004/arth-semlayer:latest
    ```

=== "Governance Console (Web UI)"

    ```bash
    docker run --rm -p 8080:8080 \
      -e SEMLAYER_SERVE_MODE=web \
      ghcr.io/riturajsingh2004/arth-semlayer:latest
    ```

For full Google Cloud Run IAM (`--no-allow-unauthenticated`), Secret Manager, Cloud Scheduler canary jobs, and Cloud Logging alert filters, see [`deploy/cloudrun/README.md`](https://github.com/RiturajSingh2004/arth-semlayer/blob/main/deploy/cloudrun/README.md).

---

## Empirical Governance Benchmarks

Reproducible evaluation comparing raw text-to-SQL against `arth-semlayer`'s certification-gated MCP server across 33 tuned questions and 18 held-out questions (including unmodeled metrics, sensitive PII columns, unauthorized role requests, and multi-hop cohorts):

| Evaluation Arm | Tuned Set (33 Qs) | Held-Out Set (18 Qs) | Refusals on Unmodeled / Unauthorized |
|---|---|---|---|
| **Oracle (`semlayer eval --oracle`)** | **33 / 33** (DuckDB & BigQuery MCP) | — | 100% |
| **Raw Text-to-SQL Baseline (Gemini)** | Hallucinates definitions & leaks restricted data | Leaks / guesses on unmodeled questions | **0 / 8** tuned · **0 / 5** held-out |
| **ARTH: Semantic Layer (Gemini + MCP)** | **33 / 33** | **17 / 18** (**0** wrong answers) | **8 / 8** tuned · **5 / 5** held-out |

Run the offline oracle benchmark locally at any time with zero API keys:

```bash
uv run semlayer demo --no-llm
uv run semlayer eval --oracle
```

Full per-question traces and Gemini/Qwen comparisons are documented in [`EVAL.md`](https://github.com/RiturajSingh2004/arth-semlayer/blob/main/EVAL.md).
