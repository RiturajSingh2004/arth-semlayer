"""Optional Google ADK helpers: McpToolset factory and session-state role-binding callback."""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any

ROLE_AWARE_TOOLS: frozenset[str] = frozenset(
    {"query_metric", "query_metrics", "traverse_graph", "report_gap", "report_issue"}
)


def make_role_binding_callback(
    state_key: str = "semlayer_role",
    *,
    default_role: str | None = None,
    strict: bool = True,
    server_bound: bool = False,
    tool_names: Sequence[str] | frozenset[str] = ROLE_AWARE_TOOLS,
) -> Callable[[Any, dict[str, Any], Any], dict[str, Any] | None]:
    """Create an ADK `before_tool_callback` that binds caller roles from verified session state.

    Attach this callback to an ADK `Agent` / `LlmAgent` to prevent prompt-injected role escalation:
    - When `server_bound=False` (multi-role stdio server), reads `tool_context.state[state_key]`,
      refuses mismatched LLM-supplied `as_role` values (when `strict=True`), and injects the
      verified role into `args["as_role"]`.
    - When `server_bound=True` (HTTP JWT/header-bound or `semlayer serve --role` server), strips
      or refuses any LLM-supplied `as_role` so the server-bound principal is never overridden.
    """
    guarded = frozenset(tool_names)

    def _before_tool_callback(tool: Any, args: dict[str, Any], tool_context: Any) -> dict[str, Any] | None:
        name = getattr(tool, "name", "") or str(tool)
        if name not in guarded:
            return None

        supplied = str(args.get("as_role") or "").strip()
        if server_bound:
            if supplied and strict:
                return {
                    "error": (
                        "role escalation refused: caller role is bound by server and "
                        "LLM-supplied as_role is not permitted"
                    )
                }
            args.pop("as_role", None)
            return None

        state = getattr(tool_context, "state", None)
        raw_role = state.get(state_key) if isinstance(state, Mapping) else None
        verified = str(raw_role or default_role or "").strip()
        if not verified:
            return {
                "error": f"access denied: missing verified caller role in session state ({state_key!r})"
            }
        if strict and supplied and supplied != verified:
            return {
                "error": (
                    f"role escalation refused: session role is {verified!r}, "
                    f"cannot invoke {name} as {supplied!r}"
                )
            }
        args["as_role"] = verified
        return None

    return _before_tool_callback


def create_adk_mcp_toolset(
    *,
    url: str | None = None,
    bearer_token: str | None = None,
    headers: Mapping[str, str] | None = None,
    command: str = "semlayer",
    args: Sequence[str] = ("serve",),
    env: Mapping[str, str] | None = None,
    timeout: float = 60.0,
) -> Any:
    """Create a Google ADK `McpToolset` wired to `arth-semlayer` over Streamable HTTP or stdio."""
    try:
        from google.adk.tools.mcp_tool import McpToolset
        from google.adk.tools.mcp_tool.mcp_session_manager import (
            StdioConnectionParams,
            StreamableHTTPConnectionParams,
        )
    except ImportError as e:
        raise RuntimeError(
            "google-adk is required for semlayer.adk.create_adk_mcp_toolset; "
            "install with `pip install 'arth-semlayer[adk]'` or `pip install google-adk`"
        ) from e

    if url:
        hdrs = dict(headers or {})
        if bearer_token:
            hdrs.setdefault("Authorization", f"Bearer {bearer_token}")
        return McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url=url,
                headers=hdrs or None,
                timeout=timeout,
            )
        )

    from mcp import StdioServerParameters

    merged_env = {**os.environ, **(dict(env) if env else {})}
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=command,
                args=list(args),
                env=merged_env,
            ),
            timeout=timeout,
        )
    )
