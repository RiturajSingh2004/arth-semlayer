"""Extensive tests for read-only PostgreSQL warehouse adapter, full compiler dialect parity, and pg_stat_statements."""
import datetime

import pytest
import sqlglot
from sqlglot import exp

from semlayer.cli import main
from semlayer.compiler import SimpleCompiler
from semlayer.core import Config, Metric, State
from semlayer.graph import Graph
from semlayer.serve.service import Service
from semlayer.warehouse import make_warehouse
from semlayer.warehouse.postgres import (
    PostgresWarehouse,
    normalise_pg_query_tables,
    translate_sql_to_postgres,
)


class _FakeCursor:
    def __init__(self, log: list, rows: list[tuple], cols: list[str]):
        self._log = log
        self._rows = rows
        self.description = [(c,) for c in cols]
        self.closed = False

    def execute(self, sql: str, params=None):
        self._log.append((sql, list(params) if params is not None else None))

    def fetchall(self):
        return list(self._rows)

    def fetchmany(self, n: int):
        return list(self._rows[:n])

    def close(self):
        self.closed = True


class _FakeConn:
    def __init__(self, handler=None):
        self.log: list = []
        self._handler = handler
        self.closed = False

    def cursor(self):
        cols, rows = self._handler(self.log) if self._handler else ([], [])
        return _FakeCursor(self.log, rows, cols)

    def close(self):
        self.closed = True


def _assert_valid_postgres_pyformat(pg_sql: str, pg_params: list) -> exp.Select:
    assert pg_sql.count("%s") == len(pg_params), (pg_sql, pg_params)
    assert "?" not in pg_sql
    # Replace %s with literal 1 / 'x' sentinel and unescape %% -> % to verify Postgres parser accepts it
    check_sql = pg_sql.replace("%s", "NULL").replace("%%", "%")
    parsed = sqlglot.parse_one(check_sql, read="postgres")
    assert isinstance(parsed, exp.Select)
    return parsed


def test_translate_sql_qualifies_schema_converts_placeholders_arrays_and_escapes_percent():
    sql, params = translate_sql_to_postgres(
        "SELECT method, SUM(amount) AS revenue FROM payments "
        "WHERE status = '100% ok' AND method = ? AND list_contains(?, customer_id) "
        "GROUP BY method",
        ["card", [1, 2, 3]],
        schema="analytics",
    )
    assert '"analytics"."payments"' in sql
    assert "ANY(%s)" in sql
    assert "100%% ok" in sql
    _assert_valid_postgres_pyformat(sql, params)
    assert params == ["card", [1, 2, 3]]


def test_translate_sql_handles_empty_entity_keys_and_all_time_grains():
    for grain in ("day", "week", "month", "quarter", "year"):
        sql, params = translate_sql_to_postgres(
            f"SELECT CAST(DATE_TRUNC('{grain}', CAST(paid_at AS DATE)) AS DATE) AS period, "
            "SUM(amount) AS revenue FROM payments "
            "WHERE paid_at >= ? AND list_contains(?, customer_id) GROUP BY 1",
            [datetime.date(2025, 1, 1), []],
            schema="public",
        )
        assert f"DATE_TRUNC('{grain}'" in sql
        assert "FALSE" in sql
        assert "ANY" not in sql
        _assert_valid_postgres_pyformat(sql, params)
        assert params == [datetime.date(2025, 1, 1)]


def test_full_compiler_feature_matrix_translates_to_valid_postgres(env):
    """Compile simple, ratio, derived, multi-metric CTE, M:1 join, filters, time_range, and Graph SQL to Postgres."""
    # Add and certify time_dimension + ratio + derived metrics on env.reg
    rev = env.reg.get("metric", "revenue")
    env.reg.put_draft(rev.model_copy(update={"time_dimension": "paid_at", "dimensions": ["method"]}))
    env.reg.certify("metric", "revenue", by="test")

    oc = env.reg.get("metric", "order_count")
    env.reg.put_draft(oc.model_copy(update={"time_dimension": "ordered_at", "dimensions": ["status"]}))
    env.reg.certify("metric", "order_count", by="test")

    aov = Metric(
        name="aov",
        metric_type="ratio",
        numerator="revenue",
        denominator="order_count",
        owner="fin",
    )
    env.reg.put_draft(aov)
    env.reg.certify("metric", "aov", owner="fin", by="test")

    net = Metric(
        name="net_rev",
        metric_type="derived",
        formula="revenue * 0.9 - 10",
        owner="fin",
    )
    env.reg.put_draft(net)
    env.reg.certify("metric", "net_rev", owner="fin", by="test")

    executed: list[tuple[str, list]] = []

    class _MatrixConn(_FakeConn):
        def cursor(self):
            class _Cur(_FakeCursor):
                def execute(inner_self, sql, params=None):
                    p = list(params) if params is not None else []
                    _assert_valid_postgres_pyformat(sql, p)
                    executed.append((sql, p))
                    inner_self.description = [("col1",), ("col2",)]
                    inner_self._rows = [("v", 42.0)]

            return _Cur(self.log, [], [])

    wh = PostgresWarehouse(connection=_MatrixConn(), schema="dw")
    svc = Service(env.reg, wh, log=False, clock=lambda: datetime.date(2025, 6, 15))

    # 1. Simple metric + M:1 joined dimension (`Customer.region`) + `in` / `ne` / `is_null` filters + entity_keys
    svc.query_metric(
        "revenue",
        dims=["method", "Customer.region"],
        filters=[
            {"field": "method", "op": "in", "value": ["card", "bank"]},
            {"field": "Customer.region", "op": "ne", "value": "APAC"},
            {"field": "method", "op": "is_null", "value": False},
        ],
        entity_keys=[10, 20],
        time_grain="month",
        time_range="last_30_days",
        order_by="-revenue",
        limit=25,
        as_role="finance",
    )

    # 2. Ratio metric (`aov`) with `NULLIF(..., 0)` and `DOUBLE PRECISION` cast
    svc.query_metric("aov", as_role="finance")

    # 3. Derived metric (`net_rev`)
    svc.query_metric("net_rev", as_role="finance")

    # 4. Multi-metric CTE (`FULL OUTER JOIN ... IS NOT DISTINCT FROM`)
    svc.query_metrics(["revenue", "aov", "net_rev"], time_grain="quarter", as_role="finance")

    # 5. Graph multi-hop traversal
    g = Graph(env.reg.certified("entity"), env.reg.certified("edge"))
    g.traverse(wh, "Customer", ["HAS_ORDER"], {"Order": {"status": "completed"}})

    assert len(executed) == 5
    # Verify CTE multi-metric join emitted valid Postgres `FULL OUTER JOIN` + `IS NOT DISTINCT FROM`
    cte_sql = executed[3][0]
    assert "FULL OUTER JOIN" in cte_sql and "IS NOT DISTINCT FROM" in cte_sql
    assert '"dw"."payments"' in cte_sql and '"dw"."orders"' in cte_sql


def test_translate_sql_blocks_writes_multistatement_and_null_bytes():
    for bad in (
        "DROP TABLE payments",
        "DELETE FROM payments WHERE id = 1",
        "UPDATE payments SET amount = 0",
        "INSERT INTO payments VALUES (1)",
        "SELECT 1; DROP TABLE payments",
        "SELECT 1\x00",
    ):
        with pytest.raises(ValueError):
            translate_sql_to_postgres(bad, [])

    with pytest.raises(ValueError, match="placeholder count mismatch"):
        translate_sql_to_postgres("SELECT * FROM payments WHERE method = ?", [])

    with pytest.raises(ValueError, match="invalid identifier"):
        translate_sql_to_postgres("SELECT 1 FROM payments", [], schema="public; DROP TABLE x")


def test_normalise_pg_query_tables_and_cli_ingest_from_pg_stats(tmp_path, monkeypatch):
    norm = normalise_pg_query_tables(
        'SELECT status, SUM(amount) AS revenue FROM "analytics"."payments" WHERE status = \'success\' GROUP BY status',
        schema="analytics",
    )
    assert "analytics" not in norm and "payments" in norm

    class _PgStatsConn(_FakeConn):
        def cursor(self):
            class _Cur(_FakeCursor):
                def execute(inner_self, sql, params=None):
                    if "information_schema.columns" in sql:
                        inner_self.description = [("table_name",), ("column_name",), ("data_type",)]
                        inner_self._rows = [
                            ("payments", "id", "integer"),
                            ("payments", "amount", "numeric"),
                            ("payments", "status", "text"),
                        ]
                    elif "pg_stat_statements" in sql:
                        inner_self.description = [("rolname",), ("query",)]
                        inner_self._rows = [
                            (
                                "fin_bot",
                                'SELECT SUM(amount) AS total_rev FROM "analytics"."payments" WHERE status = \'paid\';',
                            ),
                        ]

            return _Cur(self.log, [], [])

    fake_wh = PostgresWarehouse(connection=_PgStatsConn(), schema="analytics")
    assert fake_wh._session_options() == "-c default_transaction_read_only=on -c statement_timeout=15000"

    monkeypatch.setattr("semlayer.cli._wh", lambda cfg, read_only=True: fake_wh)
    cfg_path = tmp_path / "semlayer.yaml"
    reg_dir = tmp_path / "defs"
    cfg_path.write_text(f"warehouse: postgres\npg_dsn: postgresql://ro@h/db\npg_schema: analytics\nregistry: {reg_dir}\nllm_provider: none\n")

    main(["--config", str(cfg_path), "--no-llm", "ingest", "--from-pg-stats"])
    main(["--config", str(cfg_path), "--no-llm", "draft"])

    from semlayer.registry import Registry

    reg = Registry(reg_dir)
    m = reg.get("metric", "total_rev")
    assert m is not None and m.state is State.draft
    assert m.table == "payments" and m.agg == "sum" and m.column == "amount"


def test_make_warehouse_postgres_requires_dsn_and_passes_options(monkeypatch):
    monkeypatch.delenv("SEMLAYER_PG_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(warehouse="postgres", pg_dsn="")
    with pytest.raises(ValueError, match="PostgreSQL warehouse requires a DSN"):
        make_warehouse(cfg)

    cfg_ok = Config(
        warehouse="postgres",
        pg_dsn="postgresql://ro@localhost/app",
        pg_schema="analytics",
        pg_statement_timeout_ms=5000,
    )
    wh = make_warehouse(cfg_ok)
    assert isinstance(wh, PostgresWarehouse)
    assert wh.schema_name == "analytics"
    assert wh._session_options() == "-c default_transaction_read_only=on -c statement_timeout=5000"
    assert isinstance(Service(None, wh, log=False).compiler, SimpleCompiler)  # type: ignore[arg-type]
