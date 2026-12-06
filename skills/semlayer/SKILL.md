---
name: semlayer
description: Use when answering business or analytical data questions through the arth-semlayer MCP server. Defines how to discover certified metrics, slice by dimensions/time/joins, handle server-bound vs caller roles, cite versions, and abstain safely.
---

# arth-semlayer Agent Instructions

1. **Discover before querying:** Call `search_metrics(query=...)` or `list_metrics()` first, and call `describe_metric(name)` when you need exact dimensions, `time_dimension`, `joinable_dimensions`, formula, or filters.
2. **No raw SQL:** Compute numbers **only** with `query_metric` (or `query_metrics` when comparing multiple metrics at the same grain without fan-out). Never attempt raw SQL.
3. **Always cite provenance:** Cite the certified metric `name` and `version` (for example, `revenue (v2)`) in every numerical answer.
4. **Role discipline (`as_role`):**
   - If the MCP server is role-bound (`semlayer serve --role ...` or Streamable HTTP with Bearer JWT / gateway header auth), **omit `as_role`**.
   - In multi-role local mode, pass the user's verified role in `as_role` and **never** escalate to another role after an access refusal.
5. **Time grains, filters & safe joins:**
   - Use `time_grain` (`day`, `week`, `month`, `quarter`, `year`) and `time_range` (`last_30_days`, `this_month`, `last_quarter`, or `["YYYY-MM-DD", "YYYY-MM-DD"]`) when `describe_metric` lists a `time_dimension`.
   - Slice or filter across safe many-to-one relationships listed in `joinable_dimensions` using `<Entity>.<column>` (for example, `Customer.region`).
6. **Multi-hop entity cohorts (`1:N` paths):** For cohort questions across one-to-many edges (e.g., *"revenue from customers with a returned order"*), call `describe_graph()`, then `traverse_graph(start=..., path=[...], filters=...)`, and pass the returned `keys` as `entity_keys` to `query_metric`.
7. **Ambiguity & abstention:**
   - If multiple certified metrics plausibly match (e.g., `active_customers_30d` vs `active_customers_paid`), explain the options and ask the user to choose.
   - If no certified metric answers the question, state that clearly, call `report_gap(question=<verbatim user question>, reason=<why>)`, and abstain from guessing numbers.
8. **Suspected data issues:** Call `report_issue(metric=..., note=...)` if a certified result looks anomalous rather than working around the layer.
