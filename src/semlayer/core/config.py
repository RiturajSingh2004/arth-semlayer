import json
import os
import sys
import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


def emit_cloud_log(severity: str, message: str, **fields) -> None:
    """Emit Google Cloud Logging structured JSON to stderr when SEMLAYER_LOG_JSON is enabled.

    Writing to stderr preserves stdio MCP JSON-RPC framing on stdout while still being parsed
    natively as structured JSON by Cloud Run / Cloud Logging.
    """
    flag = os.environ.get("SEMLAYER_LOG_JSON", "").strip().lower()
    if flag not in {"1", "true", "yes", "on"}:
        return
    payload = {
        "severity": severity.upper(),
        "message": message,
        "component": "arth-semlayer",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **fields,
    }
    sys.stderr.write(json.dumps(payload) + "\n")
    sys.stderr.flush()


def load_dotenv(*paths: str | Path) -> None:
    """Populate unset environment variables from .env files without extra dependencies."""
    candidates = [Path(p) for p in paths] if paths else [Path(".env"), Path.home() / ".env"]
    for p in candidates:
        if not p.is_file():
            continue
        for raw in p.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in {"'", '"'}:
                v = v[1:-1]
            if k and v:
                os.environ.setdefault(k, v)


class Config(BaseModel):
    warehouse: Literal["duckdb", "bigquery", "postgres"] = "duckdb"
    db: str = "examples/jaffle_shop/jaffle.duckdb"
    bq_project: str = ""  # data project (set in semlayer.yaml, SEMLAYER_BQ_PROJECT, or GOOGLE_CLOUD_PROJECT)
    bq_job_project: str = ""  # optional billing/quota project for cross-project BigQuery MCP queries
    bq_dataset: str = "jaffle_shop"
    bq_location: str = "region-us"  # INFORMATION_SCHEMA.JOBS region qualifier (e.g. region-us, region-eu)
    bq_mcp_url: str = "https://bigquery.googleapis.com/mcp"
    bq_service_account: str | None = None
    bq_max_bytes: int = 100_000_000  # dry-run byte cap (0 disables dry-run)
    # PostgreSQL warehouse (SEMLAYER_WAREHOUSE=postgres, SEMLAYER_PG_DSN)
    pg_dsn: str = ""
    pg_schema: str = "public"
    pg_statement_timeout_ms: int = 15_000
    registry: str = "definitions"
    query_log: str = "examples/jaffle_shop/query_log.jsonl"
    docs: str | None = None  # optional dbt manifest.json
    # Governance & runtime limits (ADR-031, ADR-032, ADR-037)
    bound_role: str | None = None
    timezone: str = "UTC"
    max_rows: int = 1000
    max_groups: int = 1000
    max_filter_list: int = 500
    log_json: bool = False
    # Streamable HTTP MCP transport & per-request authentication (v0.2.0)
    mcp_transport: Literal["stdio", "http"] = "stdio"
    mcp_path: str = "/mcp"
    allowed_hosts: list[str] = Field(default_factory=list)
    jwt_secret: str | None = None
    jwt_role_claim: str = "role"
    jwt_issuer: str | None = None
    jwt_audience: str | None = None
    jwt_require_exp: bool = True
    role_header: str | None = None
    gateway_secret_header: str = "X-Semlayer-Gateway-Secret"
    gateway_secret: str | None = None
    role_map: dict[str, str] = Field(default_factory=dict)
    # LLM (on by default). AI Studio Gemini API is the primary provider (GEMINI_API_KEY);
    # local engines ("ollama", "openai") remain secondary options, and "none" (--no-llm) turns it off.
    llm_provider: Literal["gemini", "ollama", "openai", "none"] = "gemini"
    llm_model: str | None = "gemini-3.5-flash-lite"
    llm_url: str | None = None
    llm_api_key_env: str | None = None  # defaults to GEMINI_API_KEY when llm_provider == "gemini"
    llm_max_tokens: int = 512
    llm_reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = "low"
    llm_rpm: float | None = None  # requests/min pacing (None = 15 for gemini, 0 for local)

    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        p = Path(path or "semlayer.yaml")
        return cls(**(yaml.safe_load(p.read_text()) or {})) if p.exists() else cls()
