"""Import dbt MetricFlow `semantic_manifest.json` into draft Entity, Edge, and Metric definitions."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from semlayer.core import Edge, Entity, Evidence, Metric, Node
from semlayer.core.models import IDENT, parse_derived_formula

_DBT_AGG_MAP = {
    "sum": "sum",
    "count": "count",
    "count_distinct": "count_distinct",
    "average": "avg",
    "avg": "avg",
    "min": "min",
    "max": "max",
}


def _safe_ident(raw: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", (raw or "").strip()).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"m_{cleaned}"
    return cleaned


def _pascal(raw: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", (raw or "").strip()) if p]
    name = "".join(p[:1].upper() + p[1:] for p in parts) or "Entity"
    return f"E{name}" if name[0].isdigit() else name


def _table_from_model(sm: dict) -> str:
    rel = sm.get("node_relation") or {}
    if rel.get("alias"):
        return _safe_ident(str(rel["alias"]))
    rel_name = str(rel.get("relation_name") or "").strip()
    if rel_name:
        tail = rel_name.split(".")[-1].strip('`"[]')
        return _safe_ident(tail)
    return _safe_ident(str(sm.get("name") or "table"))


def _extract_filter_sql(flt: dict | None) -> list[str]:
    if not isinstance(flt, dict):
        return []
    raw = str(flt.get("where_sql_template") or "").strip()
    if not raw or "{{" in raw or "}}" in raw:
        return []
    return [raw]


def _ref_name(obj) -> str | None:
    if isinstance(obj, str) and obj.strip():
        return obj.strip()
    if isinstance(obj, dict):
        val = obj.get("name")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _rewrite_derived_aliases(expr: str, alias_map: dict[str, str]) -> str:
    """Replace dbt metric input aliases in `expr` with canonical metric names via Python AST."""
    if not alias_map or not expr.strip():
        return expr
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return expr

    class _Sub(ast.NodeTransformer):
        def visit_Name(self, node: ast.Name) -> ast.AST:
            if node.id in alias_map:
                return ast.Name(id=alias_map[node.id], ctx=node.ctx)
            return node

    return ast.unparse(_Sub().visit(tree))


def import_dbt_semantic_manifest(path: str | Path) -> tuple[list[Node], list[str]]:
    """Parse dbt `semantic_manifest.json` into draft Entity, Edge, and Metric nodes.

    Returns `(nodes, skipped_messages)`. Every imported node starts in `State.draft`.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    sem_models = data.get("semantic_models") or []
    raw_metrics = data.get("metrics") or []

    nodes: list[Node] = []
    skipped: list[str] = []

    # Track semantic models, primary entities, and measures
    primary_by_entity_id: dict[str, tuple[Entity, str]] = {}
    model_info: dict[str, dict] = {}
    measures: dict[str, dict] = {}
    pending_foreign: list[tuple[str, str, str, str]] = []  # (model_name, ent_name, expr, table)

    for sm in sem_models:
        if not isinstance(sm, dict):
            continue
        sm_name = str(sm.get("name") or "")
        table = _table_from_model(sm)
        defaults = sm.get("defaults") or {}
        default_time_dim = defaults.get("agg_time_dimension")

        dims: list[str] = []
        time_dims: list[str] = []
        for d in sm.get("dimensions") or []:
            if not isinstance(d, dict):
                continue
            d_col = _safe_ident(str(d.get("expr") or d.get("name") or ""))
            if not IDENT.match(d_col):
                continue
            if str(d.get("type") or "").lower() == "time":
                if d_col not in time_dims:
                    time_dims.append(d_col)
            else:
                if d_col not in dims:
                    dims.append(d_col)

        if default_time_dim:
            dt = _safe_ident(str(default_time_dim))
            if dt not in time_dims and IDENT.match(dt):
                time_dims.insert(0, dt)
        primary_time = time_dims[0] if time_dims else None

        primary_ent: Entity | None = None
        for ent in sm.get("entities") or []:
            if not isinstance(ent, dict):
                continue
            etype = str(ent.get("type") or "").lower()
            ename_raw = str(ent.get("name") or "")
            ecol = _safe_ident(str(ent.get("expr") or ename_raw or "id"))
            if etype == "primary":
                ent_pascal = _pascal(ename_raw or table)
                existing_pair = primary_by_entity_id.get(ename_raw.lower())
                if existing_pair is not None and existing_pair[0].name == ent_pascal:
                    primary_ent = existing_pair[0]
                else:
                    e_node = Entity(
                        name=ent_pascal,
                        table=table,
                        key=ecol,
                        description=str(ent.get("description") or sm.get("description") or ""),
                        evidence=Evidence(
                            source="dbt_semantic_manifest",
                            lineage=[f"{table}.{ecol}"],
                            explanation=f"Imported primary entity from dbt semantic model '{sm_name}'",
                        ),
                    )
                    primary_ent = e_node
                    primary_by_entity_id[ename_raw.lower()] = (e_node, table)
                    nodes.append(e_node)
            elif etype == "foreign":
                pending_foreign.append((sm_name, ename_raw.lower(), ecol, table))

        model_info[sm_name] = {
            "table": table,
            "dims": dims,
            "time_dims": time_dims,
            "time_dim": primary_time,
            "entity": primary_ent,
        }

        for ms in sm.get("measures") or []:
            if not isinstance(ms, dict):
                continue
            m_name = str(ms.get("name") or "")
            raw_agg = str(ms.get("agg") or "").lower()
            agg = _DBT_AGG_MAP.get(raw_agg)
            if not m_name or agg is None:
                skipped.append(f"measure '{m_name}': unsupported agg {raw_agg!r}")
                continue
            expr = str(ms.get("expr") or m_name).strip()
            if expr in {"1", "*"} and agg == "count":
                col = "*"
            elif IDENT.match(expr):
                col = expr
            else:
                skipped.append(f"measure '{m_name}': non-column expr {expr!r}")
                continue
            measures[m_name] = {
                "name": m_name,
                "table": table,
                "agg": agg,
                "column": col,
                "dims": dims,
                "time_dims": time_dims,
                "time_dim": primary_time,
                "entity": primary_ent.name if primary_ent else None,
                "entity_key": primary_ent.key if primary_ent else None,
                "description": str(ms.get("description") or ""),
                "model": sm_name,
                "create_metric": bool(ms.get("create_metric")),
            }

    # Resolve foreign entities -> Edge drafts (parent -HAS_CHILD-> child, one_to_many)
    seen_edges: set[str] = set()
    for sm_name, f_ent_id, f_col, f_table in pending_foreign:
        dst_ent = model_info.get(sm_name, {}).get("entity")
        src_pair = primary_by_entity_id.get(f_ent_id)
        if dst_ent is None or src_pair is None:
            continue
        src_ent, src_table = src_pair
        if src_ent.name == dst_ent.name:
            continue
        edge_name = f"{src_ent.name}_has_{dst_ent.name}_via_{f_col}".lower()
        if edge_name in seen_edges:
            continue
        seen_edges.add(edge_name)
        nodes.append(
            Edge(
                name=edge_name,
                src=src_ent.name,
                rel=f"HAS_{dst_ent.name.upper()}",
                dst=dst_ent.name,
                src_key=src_ent.key,
                dst_key=f_col,
                cardinality="one_to_many",
                evidence=Evidence(
                    source="dbt_semantic_manifest",
                    lineage=[f"{src_table}.{src_ent.key}", f"{f_table}.{f_col}"],
                    explanation=f"Imported FK relationship from dbt semantic model '{sm_name}'",
                ),
            )
        )

    # Convert dbt metrics (simple first, then ratio & derived)
    created_metrics: dict[str, Metric] = {}

    def _ensure_measure_metric(measure_name: str) -> str | None:
        m_ident = _safe_ident(measure_name)
        if m_ident in created_metrics:
            return m_ident
        ms = measures.get(measure_name)
        if ms is None:
            return None
        metric = Metric(
            name=m_ident,
            metric_type="simple",
            concept=m_ident,
            description=ms["description"] or f"Imported dbt measure '{measure_name}'",
            table=ms["table"],
            agg=ms["agg"],
            column=ms["column"],
            dimensions=list(ms["dims"]),
            time_dimension=ms["time_dim"],
            time_dimensions=list(ms["time_dims"]),
            entity=ms["entity"],
            entity_key=ms["entity_key"],
            evidence=Evidence(
                source="dbt_semantic_manifest",
                lineage=[f"{ms['table']}.{ms['column']}"] if ms["column"] != "*" else [ms["table"]],
                explanation=f"Imported measure '{measure_name}' from dbt model '{ms['model']}'",
            ),
        )
        created_metrics[m_ident] = metric
        nodes.append(metric)
        return m_ident

    deferred_composites: list[dict] = []
    for rm in raw_metrics:
        if not isinstance(rm, dict):
            continue
        m_type = str(rm.get("type") or "").lower()
        raw_name = str(rm.get("name") or "")
        m_name = _safe_ident(raw_name)
        tp = rm.get("type_params") or {}
        if m_type == "simple":
            ms_name = _ref_name(tp.get("measure"))
            if not ms_name or ms_name not in measures:
                skipped.append(f"metric '{raw_name}': backing measure {ms_name!r} not found or unsupported")
                continue
            ms = measures[ms_name]
            filters = _extract_filter_sql(rm.get("filter"))
            metric = Metric(
                name=m_name,
                metric_type="simple",
                concept=m_name,
                description=str(rm.get("description") or rm.get("label") or ms["description"] or ""),
                table=ms["table"],
                agg=ms["agg"],
                column=ms["column"],
                filters=filters,
                dimensions=list(ms["dims"]),
                time_dimension=ms["time_dim"],
                time_dimensions=list(ms["time_dims"]),
                entity=ms["entity"],
                entity_key=ms["entity_key"],
                evidence=Evidence(
                    source="dbt_semantic_manifest",
                    lineage=[f"{ms['table']}.{ms['column']}"] if ms["column"] != "*" else [ms["table"]],
                    explanation=f"Imported dbt simple metric '{raw_name}' (measure: {ms_name})",
                ),
            )
            created_metrics[m_name] = metric
            nodes.append(metric)
        elif m_type in {"ratio", "derived"}:
            deferred_composites.append(rm)
        else:
            skipped.append(f"metric '{raw_name}': unsupported dbt metric type {m_type!r}")

    # Materialize dbt measures flagged with `create_metric: true` when not already defined in `metrics`
    for ms_name, ms in measures.items():
        if ms.get("create_metric"):
            _ensure_measure_metric(ms_name)

    for rm in deferred_composites:
        m_type = str(rm.get("type") or "").lower()
        raw_name = str(rm.get("name") or "")
        m_name = _safe_ident(raw_name)
        tp = rm.get("type_params") or {}
        if m_type == "ratio":
            num_raw = _ref_name(tp.get("numerator"))
            den_raw = _ref_name(tp.get("denominator"))
            num = _safe_ident(num_raw) if num_raw else None
            den = _safe_ident(den_raw) if den_raw else None
            if num and num not in created_metrics and num_raw:
                num = _ensure_measure_metric(num_raw)
            if den and den not in created_metrics and den_raw:
                den = _ensure_measure_metric(den_raw)
            if not num or not den or num not in created_metrics or den not in created_metrics:
                skipped.append(f"ratio metric '{raw_name}': missing numerator/denominator ({num_raw}, {den_raw})")
                continue
            shared_dims = sorted(
                set(created_metrics[num].dimensions) & set(created_metrics[den].dimensions)
            )
            metric = Metric(
                name=m_name,
                metric_type="ratio",
                concept=m_name,
                description=str(rm.get("description") or rm.get("label") or ""),
                numerator=num,
                denominator=den,
                dimensions=shared_dims,
                time_dimension=created_metrics[num].time_dimension or created_metrics[den].time_dimension,
                evidence=Evidence(
                    source="dbt_semantic_manifest",
                    lineage=[num, den],
                    explanation=f"Imported dbt ratio metric '{raw_name}' ({num} / {den})",
                ),
            )
            created_metrics[m_name] = metric
            nodes.append(metric)
        elif m_type == "derived":
            alias_map: dict[str, str] = {}
            for item in tp.get("metrics") or []:
                if isinstance(item, dict) and item.get("name") and item.get("alias"):
                    alias_map[_safe_ident(str(item["alias"]))] = _safe_ident(str(item["name"]))
            raw_expr = str(tp.get("expr") or "").strip()
            expr = _rewrite_derived_aliases(raw_expr, alias_map)
            try:
                refs = parse_derived_formula(expr)
            except ValueError as e:
                skipped.append(f"derived metric '{raw_name}': {e}")
                continue
            missing = [r for r in refs if r not in created_metrics]
            if missing:
                skipped.append(f"derived metric '{raw_name}': unresolved inputs {missing}")
                continue
            shared_dims = sorted(
                set.intersection(*(set(created_metrics[r].dimensions) for r in refs))
            )
            metric = Metric(
                name=m_name,
                metric_type="derived",
                concept=m_name,
                description=str(rm.get("description") or rm.get("label") or ""),
                formula=expr,
                dimensions=shared_dims,
                time_dimension=created_metrics[refs[0]].time_dimension,
                evidence=Evidence(
                    source="dbt_semantic_manifest",
                    lineage=refs,
                    explanation=f"Imported dbt derived metric '{raw_name}' ({expr})",
                ),
            )
            created_metrics[m_name] = metric
            nodes.append(metric)

    return nodes, skipped
