"""Read-only PostgreSQL warehouse adapter with sqlglot AST validation and dialect translation."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

import sqlglot
from sqlglot import exp

from semlayer.core.models import ident

from . import QueryResult


def _is_list_contains(node: exp.Expression) -> bool:
    if isinstance(node, exp.ArrayContains):
        return True
    return isinstance(node, exp.Anonymous) and node.name.lower() == "list_contains"


def translate_sql_to_postgres(
    sql: str,
    params: Sequence | None = None,
    *,
    schema: str = "public",
) -> tuple[str, list]:
    """Validate single-SELECT DuckDB SQL, qualify tables, and emit parameterized PostgreSQL SQL."""
    if "\x00" in sql:
        raise ValueError("null byte is not allowed in SQL")
    ident(schema)
    try:
        stmts = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.SqlglotError as e:
        raise ValueError(f"invalid SQL: {e}") from e
    if len(stmts) != 1 or not isinstance(stmts[0], exp.Select) or stmts[0].find(exp.Command):
        raise ValueError("PostgresWarehouse allows single SELECT statements only")
    tree = stmts[0]

    bound = list(params or [])
    placeholders = [n for n in tree.walk(bfs=False) if isinstance(n, exp.Placeholder)]
    if len(placeholders) != len(bound):
        raise ValueError(
            f"placeholder count mismatch: {len(placeholders)} placeholders, {len(bound)} params"
        )

    # Tag each placeholder with a stable key so sqlglot's cloning `transform()` preserves binding
    param_by_key: dict[str, object] = {}
    for idx, (ph, val) in enumerate(zip(placeholders, bound, strict=True)):
        key = f"__p{idx}__"
        ph.set("this", key)
        param_by_key[key] = val

    def _rewrite(node: exp.Expression) -> exp.Expression:
        if _is_list_contains(node):
            args = (
                list(node.expressions)
                if isinstance(node, exp.Anonymous)
                else [node.this, node.expression]
            )
            if len(args) == 2 and isinstance(args[0], exp.Placeholder):
                ph, col_expr = args[0], args[1]
                val = param_by_key.get(ph.name)
                if isinstance(val, (list, tuple)) and len(val) == 0:
                    return exp.Boolean(this=False)
                return exp.EQ(
                    this=col_expr.copy(),
                    expression=exp.Any(this=exp.Paren(this=ph.copy())),
                )
        if isinstance(node, (exp.TimestampTrunc, exp.DateTrunc)):
            raw_unit = (node.unit.name if node.unit else "").lower()
            if raw_unit in {"day", "week", "month", "quarter", "year"}:
                return exp.Anonymous(
                    this="DATE_TRUNC",
                    expressions=[exp.Literal.string(raw_unit), node.this.copy()],
                )
        return node

    tree = tree.transform(_rewrite)

    cte_names = {c.alias for c in tree.find_all(exp.CTE) if c.alias}
    for tbl in tree.find_all(exp.Table):
        if tbl.name and tbl.name not in cte_names and not tbl.db and not tbl.catalog:
            tbl.set("db", exp.Identifier(this=schema, quoted=True))
            tbl.set("this", exp.Identifier(this=tbl.name, quoted=True))

    # Walk remaining placeholders in final SQL order to preserve parameter alignment
    final_params: list = []
    for node in tree.walk(bfs=False):
        if isinstance(node, exp.Placeholder):
            val = param_by_key[node.name]
            final_params.append(list(val) if isinstance(val, tuple) else val)

    return _emit_pyformat(tree), final_params


def _emit_pyformat(tree: exp.Select) -> str:
    """Validate rendered PostgreSQL AST and emit SQL with DB-API `%s` placeholders."""
    sentinel = "__SEMLAYER_PG_PARAM__"
    clone = tree.copy()
    for node in list(clone.walk(bfs=False)):
        if isinstance(node, (exp.Placeholder, exp.Parameter)):
            node.replace(exp.Var(this=sentinel))
    rendered = clone.sql(dialect="postgres")
    # Post-parse safety check: rendered SQL must parse cleanly in Postgres dialect as a single SELECT
    check = sqlglot.parse(rendered, read="postgres")
    if (
        len(check) != 1
        or not isinstance(check[0], exp.Select)
        or list(check[0].find_all(exp.Placeholder))
    ):
        raise ValueError("rendered PostgreSQL SQL failed post-parse safety check")
    # Escape literal `%` in SQL/string literals, then swap sentinel -> %s
    return rendered.replace("%", "%%").replace(sentinel, "%s")


def normalise_pg_query_tables(sql: str, schema: str = "public") -> str:
    """Strip `<schema>.` qualifiers from historical PostgreSQL queries so single-table draft parsing matches."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except sqlglot.errors.SqlglotError:
        return sql
    if not isinstance(tree, exp.Select):
        return sql
    for tbl in tree.find_all(exp.Table):
        db = (tbl.db or "").strip('"')
        if db == schema:
            tbl.set("catalog", None)
            tbl.set("db", None)
            tbl.set("this", exp.to_identifier(tbl.name))
    return tree.sql(dialect="duckdb")


class PostgresWarehouse:
    """Read-only PostgreSQL warehouse implementing the `Warehouse` protocol."""

    dialect = "postgres"

    def __init__(
        self,
        dsn: str | None = None,
        *,
        schema: str = "public",
        statement_timeout_ms: int = 15_000,
        read_only: bool = True,
        connection=None,
    ):
        ident(schema)
        if connection is None and not (dsn and dsn.strip()):
            raise ValueError(
                "PostgreSQL warehouse requires a DSN: set pg_dsn in semlayer.yaml, "
                "SEMLAYER_PG_DSN, or DATABASE_URL"
            )
        self._dsn = (dsn or "").strip()
        self.schema_name = schema
        self.statement_timeout_ms = max(0, int(statement_timeout_ms))
        self.read_only = read_only
        self._con = connection
        self._owns = connection is None

    def _session_options(self) -> str:
        opts = []
        if self.read_only:
            opts.append("-c default_transaction_read_only=on")
        if self.statement_timeout_ms > 0:
            opts.append(f"-c statement_timeout={self.statement_timeout_ms}")
        return " ".join(opts)

    def _connect(self):
        if self._con is not None:
            return self._con
        options_str = self._session_options()
        try:
            import psycopg

            self._con = psycopg.connect(
                self._dsn,
                autocommit=True,
                options=options_str,
            )
            return self._con
        except ImportError:
            pass
        try:
            import psycopg2

            con = psycopg2.connect(self._dsn, options=options_str)
            con.set_session(readonly=True, autocommit=True)
            self._con = con
            return self._con
        except ImportError as e:
            raise RuntimeError(
                "psycopg is required for PostgreSQL warehouses; install with "
                "`pip install 'arth-semlayer[postgres]'` or `uv sync --extra postgres`"
            ) from e

    def query(
        self,
        sql: str,
        params: Sequence | None = None,
        max_rows: int | None = None,
    ) -> QueryResult:
        pg_sql, pg_params = translate_sql_to_postgres(sql, params, schema=self.schema_name)
        con = self._connect()
        cur = con.cursor()
        try:
            if pg_params:
                cur.execute(pg_sql, pg_params)
            else:
                cur.execute(pg_sql)
            cols = [d[0] for d in (cur.description or [])]
            raw = cur.fetchmany(max_rows) if max_rows is not None else cur.fetchall()
            return QueryResult(cols, [list(r) for r in raw])
        finally:
            cur.close()

    def schema(self) -> dict[str, dict[str, str]]:
        con = self._connect()
        cur = con.cursor()
        try:
            cur.execute(
                "SELECT table_name, column_name, data_type "
                "FROM information_schema.columns "
                "WHERE table_schema = %s "
                "ORDER BY table_name, ordinal_position",
                [self.schema_name],
            )
            rows = cur.fetchall()
        finally:
            cur.close()
        out: dict[str, dict[str, str]] = defaultdict(dict)
        for t, c, d in rows:
            out[str(t)][str(c)] = str(d)
        return dict(out)

    def recent_queries(self, limit: int = 500) -> list[tuple[str, str]]:
        """Read historical SELECT statements from `pg_stat_statements` if installed."""
        con = self._connect()
        cur = con.cursor()
        try:
            cur.execute(
                "SELECT COALESCE(r.rolname, 'unknown'), s.query "
                "FROM pg_stat_statements s "
                "LEFT JOIN pg_roles r ON r.oid = s.userid "
                "WHERE s.query ~* '^\\s*(SELECT|WITH)\\b' "
                "ORDER BY s.calls DESC "
                "LIMIT %s",
                [max(1, int(limit))],
            )
            rows = cur.fetchall()
        finally:
            cur.close()
        return [
            (
                str(u or "unknown"),
                normalise_pg_query_tables(str(q).strip().rstrip(";"), schema=self.schema_name),
            )
            for u, q in rows
            if q
        ]

    def close(self) -> None:
        if self._owns and self._con is not None:
            self._con.close()
            self._con = None
