"""semlayer CLI: ingest | draft | review | certify | reject | edit | conflicts | serve | drift ..."""
import argparse
import json
import os
import sys
from pathlib import Path

import yaml

from semlayer.conflicts import apply_pick, apply_split, detect
from semlayer.core import KINDS, Config, Metric, Rule, State, load_dotenv, make_llm
from semlayer.draft import draft_metrics, draft_schema_metrics
from semlayer.graph import draft_graph
from semlayer.ingest import (
    Query,
    dbt_docs,
    import_dbt_semantic_manifest,
    policy_tags_snapshot,
    read_bq_jobs,
    read_pg_stats,
    read_query_log,
    schema_snapshot,
)
from semlayer.monitor import (
    feedback_summary,
    pattern_drift,
    propose_revisions,
    read_usage,
    recommend_materialized_views,
    record_value,
    run_canary,
    schema_drift,
)
from semlayer.policy import replay, suggest_rules
from semlayer.registry import Registry
from semlayer.warehouse import make_warehouse

LISTY = {"dimensions", "time_dimensions", "synonyms", "filters", "approvers", "deny_dims"}


def _wh(cfg: Config, read_only: bool = True):
    return make_warehouse(cfg, read_only=read_only)

def _kv(items: list[str]) -> dict:
    out = {}
    for it in items:
        k, _, v = it.partition("=")
        out[k] = None if v.lower() == "none" else ([x for x in v.split(",") if x] if k in LISTY else v)
    return out


# --- commands -------------------------------------------------------------------------
def cmd_ingest(a, cfg, reg):
    wh = _wh(cfg)
    try:
        schema = schema_snapshot(wh)
        policy_tags = policy_tags_snapshot(wh)
        if a.from_bq_jobs or cfg.query_log == "bigquery":
            queries = read_bq_jobs(wh, limit=a.bq_limit, days=a.bq_days)
        elif a.from_pg_stats or cfg.query_log == "postgres":
            queries = read_pg_stats(wh, limit=a.bq_limit)
        else:
            queries = read_query_log(cfg.query_log)
    finally:
        wh.close()
    docs = dbt_docs(cfg.docs) if cfg.docs else {}
    (reg.state_dir / "ingest.json").write_text(json.dumps({
        "schema": schema,
        "docs": docs,
        "policy_tags": policy_tags,
        "queries": [q.__dict__ for q in queries],
    }))
    tagged_n = sum(len(v) for v in policy_tags.values())
    print(f"ingested {len(schema)} tables, {len(queries)} queries, {len(docs)} doc entries, "
          f"{tagged_n} policy-tagged columns")


def _ingested(reg):
    p = reg.state_dir / "ingest.json"
    if not p.exists():
        sys.exit("run `semlayer ingest` first")
    d = json.loads(p.read_text())
    return d["schema"], d["docs"], [Query(**q) for q in d["queries"]], d.get("policy_tags", {})


def cmd_draft(a, cfg, reg):
    schema, docs, queries, policy_tags = _ingested(reg)
    metrics, skipped = draft_metrics(queries, schema, make_llm(cfg), docs)
    existing = {m.logic for st in (State.draft, State.certified) for m in reg.list("metric", st)}
    made = {"draft": 0, "pending": 0, "skipped": 0}
    for m in metrics:
        if m.logic in existing:
            made["skipped"] += 1
            continue
        n = 1
        while reg.get("metric", m.name):
            n += 1
            m.name = f"{m.concept}_v{n}"
        made[reg.put_draft(m)] += 1
    roles = [r for r in a.roles.split(",") if r] if a.roles else []
    nodes = draft_graph(schema) + suggest_rules(schema, roles, policy_tags=policy_tags)
    for n in nodes:
        if reg.get(n.kind, n.name) is None:
            reg.put_draft(n)
            made["draft"] += 1
    print(f"drafted: {made}; unusable queries skipped: {skipped}")


def cmd_review(a, cfg, reg):
    if a.name:
        kind = a.kind or "metric"
        n = reg.get(kind, a.name, pending=bool(reg.get(kind, a.name, pending=True)))
        if n is None:
            sys.exit("not found")
        print(json.dumps(n.model_dump(mode="json"), indent=2))
        if d := reg.diff(kind, a.name):
            print(d)
        return
    for k in [a.kind] if a.kind else KINDS:
        for n in reg.queue(k):
            tag = "revision" if n.version else "draft"
            print(f"{k:7} {n.name:40} {tag:8} usage={n.evidence.usage:<3} "
                  f"suggested_owner={n.evidence.suggested_owner or '-'}")


def cmd_certify(a, cfg, reg):
    owner = a.owner
    if a.accept_suggested and not owner:
        n = reg.get(a.kind, a.name, pending=bool(reg.get(a.kind, a.name, pending=True)))
        owner = n.evidence.suggested_owner if n else None
    n = reg.certify(a.kind, a.name, owner=owner, by=a.by, edits=_kv(a.set or []))
    print(f"certified {a.kind} {n.name} v{n.version} owner={n.owner}")


def cmd_reject(a, cfg, reg):
    reg.reject(a.kind, a.name, by=a.by)
    print(f"rejected {a.kind} {a.name}")


def cmd_edit(a, cfg, reg):
    n = reg.get(a.kind, a.name)
    if n is None:
        sys.exit("not found")
    data = {**n.model_dump(), **_kv(a.fields)}
    print(reg.put_draft(KINDS[a.kind].model_validate(data)), a.name)


def cmd_conflicts(a, cfg, reg):
    cs = detect(reg.list("metric"))
    if a.split:
        c = next((c for c in cs if c.concept == a.split and c.kind == "variant"), None)
        if not c:
            sys.exit("no such conflict")
        apply_split(reg, c, _kv(a.names or []) or None, by=a.by)
        return print("split applied")
    if a.pick:
        c = next((c for c in cs if a.pick in c.variants), None)
        if not c:
            sys.exit("no such conflict")
        apply_pick(reg, c, a.pick, by=a.by)
        return print("pick applied")
    for c in cs:
        print(f"[{c.kind}] {c.concept}: usage={c.usage}")
        for d in c.diffs:
            print("   ", d)
        for o in c.options:
            print("    option:", o)
    if not cs:
        print("no conflicts")

def cmd_rule_add(a, cfg, reg):
    try:
        rule = Rule(name=a.name, role=a.role, metric=a.metric, effect=a.effect,
                    row_filter=a.row_filter, deny_dims=[d for d in a.deny_dims.split(",") if d])
    except ValueError as e:
        sys.exit(f"invalid rule: {e}")
    print(reg.put_draft(rule), a.name)  # certify it like any other definition


def cmd_metric_add(a, cfg, reg):
    try:
        m = Metric(
            name=a.name,
            metric_type=a.type,
            concept=a.concept or a.name,
            description=a.description,
            table=a.table,
            agg=a.agg,
            column=a.column,
            numerator=a.numerator,
            denominator=a.denominator,
            formula=a.formula,
            dimensions=[d for d in a.dimensions.split(",") if d],
            time_dimension=a.time_dimension or None,
            synonyms=[s for s in a.synonyms.split(",") if s],
        )
    except ValueError as e:
        sys.exit(f"invalid metric: {e}")
    try:
        tag = reg.put_draft(m)
    except ValueError as e:
        sys.exit(f"invalid metric: {e}")
    print(tag, a.name)


def cmd_canary(a, cfg, reg):
    wh = _wh(cfg)
    try:
        res = run_canary(reg, wh, suspend=not a.dry_run, by=a.by)
    finally:
        wh.close()
    print(json.dumps(res, indent=2))
    if res["failed"]:
        sys.exit(1)


def cmd_reindex(a, cfg, reg):
    reg.reindex()
    print("indexed:", {k: len(reg.list(k)) for k in KINDS})

def cmd_serve(a, cfg, reg):
    from semlayer.serve.auth import AuthConfig
    from semlayer.serve.service import Service

    bound_role = a.role or os.environ.get("SEMLAYER_BOUND_ROLE") or cfg.bound_role
    svc = Service(
        reg,
        _wh(cfg),
        bound_role=bound_role,
        timezone=cfg.timezone,
        max_rows=cfg.max_rows,
        max_groups=cfg.max_groups,
        max_filter_list=cfg.max_filter_list,
    )
    if a.web:
        import uvicorn

        from semlayer.serve.web import create_app

        ro = a.read_only or None
        uvicorn.run(create_app(reg, svc, read_only=ro), host=a.host, port=a.port)
        return

    transport = (
        a.transport
        or os.environ.get("SEMLAYER_MCP_TRANSPORT")
        or cfg.mcp_transport
        or "stdio"
    )
    if transport == "http":
        import uvicorn

        from semlayer.serve.mcp_server import build_http_app

        auth = AuthConfig(
            jwt_secret=a.jwt_secret or os.environ.get("SEMLAYER_JWT_SECRET") or cfg.jwt_secret,
            jwt_role_claim=a.jwt_role_claim or os.environ.get("SEMLAYER_JWT_ROLE_CLAIM") or cfg.jwt_role_claim,
            jwt_issuer=os.environ.get("SEMLAYER_JWT_ISSUER") or cfg.jwt_issuer,
            jwt_audience=os.environ.get("SEMLAYER_JWT_AUDIENCE") or cfg.jwt_audience,
            jwt_require_exp=cfg.jwt_require_exp and not a.allow_jwt_no_exp,
            role_header=a.role_header or os.environ.get("SEMLAYER_ROLE_HEADER") or cfg.role_header,
            gateway_secret_header=os.environ.get("SEMLAYER_GATEWAY_SECRET_HEADER") or cfg.gateway_secret_header,
            gateway_secret=a.gateway_secret or os.environ.get("SEMLAYER_GATEWAY_SECRET") or cfg.gateway_secret,
            role_map=cfg.role_map,
        )
        raw_hosts = a.allowed_hosts or os.environ.get("SEMLAYER_ALLOWED_HOSTS") or ""
        allowed_hosts = (
            [h.strip() for h in raw_hosts.split(",") if h.strip()]
            if raw_hosts
            else list(cfg.allowed_hosts)
        )
        mcp_path = a.mcp_path or cfg.mcp_path or "/mcp"
        app = build_http_app(
            svc,
            auth=auth,
            path=mcp_path,
            stateless=not a.stateful,
            json_response=True,
            host=a.host,
            allowed_hosts=allowed_hosts or None,
        )
        uvicorn.run(app, host=a.host, port=a.port)
    else:
        from semlayer.serve.mcp_server import build_server

        build_server(svc).run()


def cmd_init(a, cfg, reg):
    """Bootstrap a semlayer.yaml config and optionally draft initial definitions from warehouse schema."""
    cfg_path = Path(a.config or "semlayer.yaml")
    new_cfg = cfg.model_copy(
        update={
            "warehouse": a.warehouse or cfg.warehouse,
            "db": a.db or cfg.db,
            "bq_project": a.bq_project or cfg.bq_project,
            "bq_dataset": a.bq_dataset or cfg.bq_dataset,
            "pg_dsn": a.pg_dsn or cfg.pg_dsn,
            "pg_schema": a.pg_schema or cfg.pg_schema,
            "registry": a.registry or cfg.registry,
        }
    )
    if not a.no_config:
        if cfg_path.exists() and not a.force:
            print(f"kept existing {cfg_path} (pass --force to overwrite)")
        else:
            data = {
                "warehouse": new_cfg.warehouse,
                "registry": new_cfg.registry,
                "llm_provider": new_cfg.llm_provider,
                "llm_model": new_cfg.llm_model,
            }
            if new_cfg.warehouse == "duckdb":
                data["db"] = new_cfg.db
            elif new_cfg.warehouse == "bigquery":
                data["bq_project"] = new_cfg.bq_project or "YOUR_PROJECT_ID"
                data["bq_dataset"] = new_cfg.bq_dataset
            elif new_cfg.warehouse == "postgres":
                data["pg_dsn"] = new_cfg.pg_dsn or "postgresql://readonly@localhost:5432/app"
                data["pg_schema"] = new_cfg.pg_schema
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
            print(f"wrote {cfg_path}")

    target_reg = Registry(new_cfg.registry, commit=a.commit)
    if not a.introspect:
        print("next: run `semlayer init --introspect` or `semlayer ingest && semlayer draft`")
        return

    wh = _wh(new_cfg)
    try:
        schema = schema_snapshot(wh)
        policy_tags = policy_tags_snapshot(wh)
    finally:
        wh.close()

    roles = [r.strip() for r in a.roles.split(",") if r.strip()] if a.roles else []
    nodes = (
        draft_graph(schema)
        + draft_schema_metrics(schema, policy_tags=policy_tags)
        + suggest_rules(schema, roles, policy_tags=policy_tags)
    )
    counts = {"metric": 0, "entity": 0, "edge": 0, "rule": 0, "skipped": 0}
    for n in nodes:
        if target_reg.get(n.kind, n.name) is not None:
            counts["skipped"] += 1
            continue
        target_reg.put_draft(n)
        counts[n.kind] += 1
    print(f"bootstrapped from {len(schema)} tables: {counts}")
    print("next: semlayer review  |  semlayer certify <name> --owner <you>  |  semlayer serve")


def cmd_import_dbt(a, cfg, reg):
    """Import dbt MetricFlow semantic_manifest.json into draft Entity, Edge, and Metric definitions."""
    nodes, skipped = import_dbt_semantic_manifest(a.manifest)
    added = {"entity": 0, "edge": 0, "metric": 0, "existing": 0}
    for n in nodes:
        if reg.get(n.kind, n.name) is not None and not a.overwrite:
            added["existing"] += 1
            continue
        reg.put_draft(n)
        added[n.kind] += 1
    print(f"imported dbt semantic manifest: {added}; skipped: {len(skipped)}")
    for msg in skipped:
        print(f"  skipped: {msg}")


def cmd_drift(a, cfg, reg):
    schema, _, _, _ = _ingested(reg)
    wh = _wh(cfg)
    try:
        changes = schema_drift(schema, schema_snapshot(wh))
        for c in changes:
            print(("BREAKING " if c.breaking else "digest   ") + str(c))
        print("opened revisions:", propose_revisions(reg, changes) or "none")
        new = pattern_drift(reg, read_query_log(cfg.query_log), schema)
        for m in new:
            print("new query variant:", m.concept, m.logic)
            reg.put_draft(m) if reg.get("metric", m.name) is None else None
        if a.values:
            for m in reg.certified("metric"):
                sql = f"SELECT {m.expression} FROM {m.table}" + (
                    " WHERE " + " AND ".join(f"({f})" for f in m.filters) if m.filters else "")
                rows = wh.query(sql).rows
                v = rows[0][0] if rows else None
                if v is not None and record_value(reg, m.name, float(v)):
                    print("ANOMALY", m.name, v)
    finally:
        wh.close()


def cmd_feedback(a, cfg, reg):
    events = read_usage(reg)
    out = feedback_summary(events, a.min_volume)
    if a.recommend_mv:
        proj = a.project or os.environ.get("SEMLAYER_BQ_PROJECT") or cfg.bq_project or "YOUR_PROJECT_ID"
        ds = a.dataset or os.environ.get("SEMLAYER_BQ_DATASET") or cfg.bq_dataset or "jaffle_shop"
        out["materialized_views"] = recommend_materialized_views(
            reg, events, project=proj, dataset=ds, min_volume=a.min_volume
        )
    print(json.dumps(out, indent=2))


def cmd_policy(a, cfg, reg):
    rules = [r.model_copy(update={"state": State.certified}) for r in reg.list("rule")
             if r.state is not State.deprecated]
    hist = [{"role": e["role"], "metric": e["metric"], "dims": []} for e in read_usage(reg)
            if e["event"] in {"query", "refused"} and e["role"]]
    for r in replay(rules, hist):
        print(r["role"], r["metric"], "ALLOW" if r["allowed"] else "DENY", r["reason"], r["row_filter"] or "")


def cmd_eval(a, cfg, reg):
    from semlayer.evaluate import main as run
    run(cfg, reg, a.arm, a.oracle, a.questions)


def cmd_demo(a, cfg, reg):
    from semlayer.demo import run
    prefix = (["--config", a.config] if a.config else []) + (["--commit"] if a.commit else [])
    run(prefix, cfg, reg, force=a.force)


def main(argv=None):
    p = argparse.ArgumentParser("semlayer")
    p.add_argument("--config", default=None)
    p.add_argument("--commit", action="store_true", help="git-commit registry changes")
    p.add_argument("--no-llm", action="store_true", help="skip the LLM (heuristic descriptions only)")
    p.add_argument("--log-json", action="store_true", help="emit Cloud Logging structured JSON to stderr")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args, **flags):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        for x in args:
            s.add_argument(x)
        for k, v in flags.items():
            s.add_argument(f"--{k.replace('_', '-')}", **v)
        return s

    add("ingest", cmd_ingest,
        from_bq_jobs=dict(action="store_true", help="ingest SELECT history from BigQuery INFORMATION_SCHEMA.JOBS_BY_PROJECT"),
        from_pg_stats=dict(action="store_true", help="ingest SELECT history from PostgreSQL pg_stat_statements"),
        bq_limit=dict(type=int, default=500),
        bq_days=dict(type=int, default=30))
    add("init", cmd_init,
        warehouse=dict(default=None, choices=["duckdb", "bigquery", "postgres"]),
        db=dict(default=None, help="DuckDB file path"),
        bq_project=dict(default=None, help="BigQuery GCP project ID"),
        bq_dataset=dict(default=None, help="BigQuery dataset name"),
        pg_dsn=dict(default=None, help="PostgreSQL connection DSN"),
        pg_schema=dict(default=None, help="PostgreSQL schema name"),
        registry=dict(default=None, help="definitions directory path"),
        roles=dict(default="", help="comma-separated roles for sensitive-column rule drafts"),
        introspect=dict(action="store_true", help="connect to warehouse and draft initial entities/metrics/rules"),
        no_config=dict(action="store_true", help="skip writing semlayer.yaml"),
        force=dict(action="store_true", help="overwrite existing semlayer.yaml"))
    add("import-dbt", cmd_import_dbt, "manifest",
        overwrite=dict(action="store_true", help="queue updates even when a definition already exists"))
    add("draft", cmd_draft, roles=dict(default="", help="comma-separated roles for sensitive-column suggestions"))
    kind = dict(default="metric", choices=list(KINDS))
    by = dict(default="human")
    s = add("review", cmd_review, kind=dict(default=None, choices=list(KINDS)))
    s.add_argument("name", nargs="?")
    s = add("certify", cmd_certify, "name", kind=kind, owner=dict(default=None), by=by,
            accept_suggested=dict(action="store_true"), set=dict(nargs="*"))
    add("reject", cmd_reject, "name", kind=kind, by=by)
    s = add("edit", cmd_edit, "name", kind=kind)
    s.add_argument("fields", nargs="*")
    add("conflicts", cmd_conflicts, split=dict(default=None), pick=dict(default=None),
        names=dict(nargs="*"), by=by)
    add("rule-add", cmd_rule_add, "name", role=dict(required=True), metric=dict(default="*"),
        effect=dict(default="allow", choices=["allow", "deny"]), row_filter=dict(default=None),
        deny_dims=dict(help="comma-separated", default=""))
    add("metric-add", cmd_metric_add, "name",
        type=dict(default="ratio", choices=["simple", "ratio", "derived"]),
        concept=dict(default=""), description=dict(default=""),
        table=dict(default=""), agg=dict(default=None, choices=["sum", "count", "count_distinct", "avg", "min", "max"]),
        column=dict(default="*"), numerator=dict(default=None), denominator=dict(default=None),
        formula=dict(default=None), dimensions=dict(default=""), time_dimension=dict(default=""),
        synonyms=dict(default=""))
    add("canary", cmd_canary, dry_run=dict(action="store_true"), by=dict(default="canary"))
    add("reindex", cmd_reindex)
    add("serve", cmd_serve, web=dict(action="store_true"), port=dict(type=int, default=8000),
        host=dict(default="127.0.0.1"), role=dict(default=None, help="bind caller role in strict mode"),
        read_only=dict(action="store_true", help="disable registry mutations in --web showcase mode"),
        transport=dict(default=None, choices=["stdio", "http"], help="MCP transport (stdio or Streamable HTTP)"),
        mcp_path=dict(default=None, help="Streamable HTTP MCP mount path (default /mcp)"),
        jwt_secret=dict(default=None, help="HS256 secret for Bearer JWT role binding over HTTP MCP"),
        jwt_role_claim=dict(default=None, help="JWT claim path containing caller role (default 'role')"),
        role_header=dict(default=None, help="trusted gateway HTTP header containing caller role/identity"),
        gateway_secret=dict(default=None, help="shared secret required alongside --role-header"),
        allowed_hosts=dict(default="", help="comma-separated Host header allowlist for HTTP MCP"),
        allow_jwt_no_exp=dict(action="store_true", help="permit HS256 JWTs without an exp claim"),
        stateful=dict(action="store_true", help="use stateful Streamable HTTP MCP sessions instead of stateless"))
    add("drift", cmd_drift, values=dict(action="store_true"))
    add("feedback", cmd_feedback, min_volume=dict(type=int, default=3),
        recommend_mv=dict(action="store_true", help="emit BigQuery Materialized View DDL recommendations"),
        project=dict(default=""), dataset=dict(default=""))
    add("policy-replay", cmd_policy)
    add("eval", cmd_eval, arm=dict(default="layer", choices=["layer", "baseline", "baseline-hints"]),
        oracle=dict(action="store_true"), questions=dict(default="eval/questions.yaml"))
    add("demo", cmd_demo, force=dict(action="store_true", help="wipe a registry that demo did not create"))
    a = p.parse_args(argv)
    load_dotenv()
    if a.no_llm:
        os.environ["SEMLAYER_LLM_PROVIDER"] = "none"
    cfg = Config.load(a.config)
    if a.log_json or cfg.log_json:
        os.environ["SEMLAYER_LOG_JSON"] = "1"
    reg = Registry(cfg.registry, commit=a.commit)
    a.fn(a, cfg, reg)


if __name__ == "__main__":
    main()
