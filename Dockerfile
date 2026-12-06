FROM python:3.12-slim

LABEL org.opencontainers.image.source="https://github.com/RiturajSingh2004/arth-semlayer" \
      org.opencontainers.image.description="Certification-gated semantic layer MCP server for BigQuery, PostgreSQL, and DuckDB with default-deny RBAC." \
      org.opencontainers.image.licenses="Apache-2.0" \
      io.modelcontextprotocol.server.name="io.github.RiturajSingh2004/arth-semlayer"

COPY --from=ghcr.io/astral-sh/uv:0.6.6 /uv /uvx /bin/

ARG EXTRAS="--extra gcp"

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    SEMLAYER_LOG_JSON=1 \
    SEMLAYER_SERVE_MODE=web \
    PORT=8080

COPY pyproject.toml uv.lock README.md ./
COPY src ./src

RUN uv sync --frozen --no-dev ${EXTRAS}

COPY semlayer.yaml ./
COPY definitions ./definitions
COPY examples/jaffle_shop ./examples/jaffle_shop

RUN SEMLAYER_LLM_PROVIDER=none uv run --no-dev semlayer --no-llm demo --force

RUN useradd --create-home --uid 10001 semlayer && chown -R semlayer:semlayer /app
USER semlayer

EXPOSE 8080

CMD ["sh", "-c", "if [ \"${SEMLAYER_SERVE_MODE}\" = \"mcp-http\" ]; then exec uv run --no-dev semlayer serve --transport http --host 0.0.0.0 --port ${PORT:-8080}; else exec uv run --no-dev semlayer serve --web --host 0.0.0.0 --port ${PORT:-8080}; fi"]
