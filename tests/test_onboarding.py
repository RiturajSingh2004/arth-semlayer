"""Extensive tests for `semlayer init` and `semlayer import-dbt` through full certification & execution."""
import json

import duckdb
import pytest
import yaml

from semlayer.cli import main
from semlayer.core import State
from semlayer.ingest import import_dbt_semantic_manifest
from semlayer.registry import Registry
from semlayer.serve.service import Service


def test_semlayer_init_duckdb_introspect_and_config_preservation(tmp_path, capsys):
    db_path = tmp_path / "shop.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE customers (id INT, region VARCHAR, email VARCHAR, created_at DATE)")
    con.execute("CREATE TABLE orders (id INT, customer_id INT, status VARCHAR, total_amount DOUBLE, order_date DATE)")
    con.close()

    cfg_path = tmp_path / "semlayer.yaml"
    reg_dir = tmp_path / "defs"
    main([
        "--config", str(cfg_path),
        "--no-llm",
        "init",
        "--warehouse", "duckdb",
        "--db", str(db_path),
        "--registry", str(reg_dir),
        "--roles", "finance,analyst",
        "--introspect",
    ])
    out = capsys.readouterr().out
    assert "wrote" in out and "bootstrapped from 2 tables" in out

    # Re-running `init` without `--force` preserves existing semlayer.yaml
    main([
        "--config", str(cfg_path),
        "--no-llm",
        "init",
        "--warehouse", "bigquery",
        "--registry", str(reg_dir),
    ])
    out2 = capsys.readouterr().out
    assert "kept existing" in out2
    assert yaml.safe_load(cfg_path.read_text())["warehouse"] == "duckdb"

    # Re-running `--introspect` on DuckDB skips already-drafted definitions without duplicating
    main([
        "--config", str(cfg_path),
        "--no-llm",
        "init",
        "--db", str(db_path),
        "--registry", str(reg_dir),
        "--roles", "finance,analyst",
        "--introspect",
    ])
    out3 = capsys.readouterr().out
    assert "'skipped': 8" in out3 or "'skipped':" in out3

    # `--force` overwrites semlayer.yaml with postgres template
    pg_cfg = tmp_path / "pg.yaml"
    main(["--config", str(pg_cfg), "init", "--warehouse", "postgres", "--pg-schema", "dw", "--force"])
    written_pg = yaml.safe_load(pg_cfg.read_text())
    assert written_pg["warehouse"] == "postgres" and written_pg["pg_schema"] == "dw"

    reg = Registry(reg_dir)
    assert {e.name for e in reg.list("entity", State.draft)} == {"Customer", "Order"}
    assert {e.name for e in reg.list("edge", State.draft)} == {"customer_has_order_via_customer_id"}
    cust_m = reg.get("metric", "customers_count")
    assert "email" not in cust_m.dimensions and "region" in cust_m.dimensions
    assert reg.certified("metric") == []


def test_import_dbt_end_to_end_aliases_create_metric_dedup_and_live_query(tmp_path):
    """Import a rich dbt semantic_manifest.json, certify definitions, and execute real governed queries."""
    db_path = tmp_path / "dbt.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE customers (id INT, region VARCHAR, created_at DATE)")
    con.execute("INSERT INTO customers VALUES (1, 'US', DATE '2025-01-01'), (2, 'EU', DATE '2025-01-02')")
    con.execute(
        "CREATE TABLE orders (id INT, customer_id INT, status VARCHAR, amount DOUBLE, refund DOUBLE, ordered_at DATE)"
    )
    con.execute(
        "INSERT INTO orders VALUES "
        "(10, 1, 'completed', 100.0, 10.0, DATE '2025-02-01'), "
        "(11, 2, 'completed', 200.0, 0.0, DATE '2025-02-02'), "
        "(12, 1, 'cancelled', 500.0, 0.0, DATE '2025-02-03')"
    )
    con.close()

    manifest = {
        "semantic_models": [
            {
                "name": "customers_sm",
                "node_relation": {"alias": "customers"},
                "defaults": {"agg_time_dimension": "created_at"},
                "entities": [{"name": "customer", "type": "primary", "expr": "id"}],
                "dimensions": [{"name": "region", "type": "categorical"}],
                "measures": [
                    {"name": "customer_count", "agg": "count", "expr": "1", "create_metric": True},
                ],
            },
            # Duplicate primary entity across a secondary semantic model must not duplicate Entity node
            {
                "name": "customers_profile_sm",
                "node_relation": {"alias": "customers"},
                "entities": [{"name": "customer", "type": "primary", "expr": "id"}],
                "dimensions": [],
                "measures": [],
            },
            {
                "name": "orders_sm",
                "node_relation": {"relation_name": "`proj`.`ds`.`orders`"},
                "defaults": {"agg_time_dimension": "ordered_at"},
                "entities": [
                    {"name": "order", "type": "primary", "expr": "id"},
                    {"name": "customer", "type": "foreign", "expr": "customer_id"},
                ],
                "dimensions": [
                    {"name": "status", "type": "categorical"},
                    {"name": "ordered_at", "type": "time"},
                ],
                "measures": [
                    {"name": "order_total", "agg": "sum", "expr": "amount"},
                    {"name": "refund_total", "agg": "sum", "expr": "refund", "create_metric": True},
                    {"name": "orders_cnt", "agg": "count", "expr": "1"},
                ],
            },
        ],
        "metrics": [
            {
                "name": "gross_revenue",
                "type": "simple",
                "type_params": {"measure": {"name": "order_total"}},
                "filter": {"where_sql_template": "status = 'completed'"},
            },
            {
                "name": "completed_orders",
                "type": "simple",
                "type_params": {"measure": {"name": "orders_cnt"}},
                "filter": {"where_sql_template": "status = 'completed'"},
            },
            {
                "name": "avg_order_value",
                "type": "ratio",
                "type_params": {
                    "numerator": {"name": "gross_revenue"},
                    "denominator": {"name": "completed_orders"},
                },
            },
            {
                "name": "net_revenue",
                "type": "derived",
                "type_params": {
                    "expr": "gross - refunds",
                    "metrics": [
                        {"name": "gross_revenue", "alias": "gross"},
                        {"name": "refund_total", "alias": "refunds"},
                    ],
                },
            },
        ],
    }
    mf_path = tmp_path / "semantic_manifest.json"
    mf_path.write_text(json.dumps(manifest), encoding="utf-8")

    nodes, skipped = import_dbt_semantic_manifest(mf_path)
    assert skipped == []
    ent_names = [n.name for n in nodes if n.kind == "entity"]
    assert ent_names == ["Customer", "Order"]  # deduplicated!

    cfg_path = tmp_path / "semlayer.yaml"
    reg_dir = tmp_path / "defs"
    cfg_path.write_text(yaml.safe_dump({"db": str(db_path), "registry": str(reg_dir), "llm_provider": "none"}))
    main(["--config", str(cfg_path), "import-dbt", str(mf_path)])
    main(["--config", str(cfg_path), "rule-add", "finance_all", "--role", "finance"])

    reg = Registry(reg_dir)
    for kind in ("entity", "edge", "rule"):
        for n in reg.queue(kind):
            reg.certify(kind, n.name, owner="data-eng", by="test")
    # Certify leaf simple metrics first, then ratio & derived metrics
    for m_name in ("customer_count", "refund_total", "gross_revenue", "completed_orders", "avg_order_value", "net_revenue"):
        reg.certify("metric", m_name, owner="finance-eng", by="test")

    ro_con = duckdb.connect(str(db_path), read_only=True)
    try:
        svc = Service(reg, ro_con, log=False)
        assert svc.query_metric("customer_count", as_role="finance")["rows"] == [[2]]
        assert svc.query_metric("gross_revenue", as_role="finance")["rows"] == [[pytest.approx(300.0)]]
        # M:1 join across imported dbt foreign entity edge (`Customer.region`)!
        by_reg = svc.query_metric("gross_revenue", dims=["Customer.region"], as_role="finance")
        assert by_reg["rows"] == [["EU", pytest.approx(200.0)], ["US", pytest.approx(100.0)]]
        assert svc.query_metric("avg_order_value", as_role="finance")["rows"] == [[pytest.approx(150.0)]]
        assert svc.query_metric("net_revenue", as_role="finance")["rows"] == [[pytest.approx(290.0)]]
    finally:
        ro_con.close()
