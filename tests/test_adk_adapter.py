"""Extensive tests for Google ADK role-binding callback and McpToolset factory."""
import sys
from types import ModuleType, SimpleNamespace

import pytest

from semlayer.adk import ROLE_AWARE_TOOLS, create_adk_mcp_toolset, make_role_binding_callback


def _tool(name: str):
    return SimpleNamespace(name=name)


def _ctx(state: dict):
    return SimpleNamespace(state=state)


def test_adk_callback_covers_all_role_aware_and_readonly_tools():
    cb = make_role_binding_callback(state_key="semlayer_role", strict=True)

    for public_tool in ("list_metrics", "search_metrics", "describe_metric", "describe_graph"):
        args: dict = {}
        assert cb(_tool(public_tool), args, _ctx({})) is None
        assert args == {}

    for guarded_tool in ROLE_AWARE_TOOLS:
        # Missing verified role fails closed
        denied = cb(_tool(guarded_tool), {}, _ctx({}))
        assert denied is not None and "access denied" in denied["error"]

        # Valid session state role is stamped into args["as_role"]
        call_args: dict = {}
        assert cb(_tool(guarded_tool), call_args, _ctx({"semlayer_role": "eu_analyst"})) is None
        assert call_args["as_role"] == "eu_analyst"

        # Matching explicit as_role is allowed; mismatched as_role is refused
        same_args = {"as_role": "eu_analyst"}
        assert cb(_tool(guarded_tool), same_args, _ctx({"semlayer_role": "eu_analyst"})) is None

        spoof_args = {"as_role": "finance"}
        esc = cb(_tool(guarded_tool), spoof_args, _ctx({"semlayer_role": "eu_analyst"}))
        assert esc is not None and "role escalation refused" in esc["error"]


def test_adk_callback_default_role_and_server_bound_modes():
    cb_def = make_role_binding_callback(state_key="role", default_role="viewer", strict=True)
    a1: dict = {}
    assert cb_def(_tool("query_metric"), a1, _ctx({})) is None
    assert a1["as_role"] == "viewer"

    # Session state overrides default_role
    a2: dict = {}
    assert cb_def(_tool("query_metric"), a2, _ctx({"role": "finance"})) is None
    assert a2["as_role"] == "finance"

    cb_srv_strict = make_role_binding_callback(server_bound=True, strict=True)
    ok_args = {"metric": "revenue"}
    assert cb_srv_strict(_tool("query_metric"), ok_args, _ctx({})) is None
    assert "as_role" not in ok_args

    bad_args = {"metric": "revenue", "as_role": "finance"}
    denied = cb_srv_strict(_tool("query_metric"), bad_args, _ctx({}))
    assert denied is not None and "role escalation refused" in denied["error"]

    cb_srv_strip = make_role_binding_callback(server_bound=True, strict=False)
    strip_args = {"metric": "revenue", "as_role": "finance"}
    assert cb_srv_strip(_tool("query_metric"), strip_args, _ctx({})) is None
    assert "as_role" not in strip_args


def test_create_adk_mcp_toolset_http_and_stdio_wiring(monkeypatch):
    # Without google.adk installed, raises helpful RuntimeError
    monkeypatch.setitem(sys.modules, "google.adk.tools.mcp_tool", None)
    with pytest.raises(RuntimeError, match="arth-semlayer\\[adk\\]"):
        create_adk_mcp_toolset(url="http://127.0.0.1:8000/mcp")

    # Stub google.adk.tools.mcp_tool to verify exact HTTP & stdio parameter construction
    fake_mcp_tool = ModuleType("google.adk.tools.mcp_tool")
    fake_session_mgr = ModuleType("google.adk.tools.mcp_tool.mcp_session_manager")

    class FakeMcpToolset:
        def __init__(self, *, connection_params):
            self.connection_params = connection_params

    class FakeStreamableHTTP:
        def __init__(self, *, url, headers=None, timeout=None):
            self.url = url
            self.headers = headers
            self.timeout = timeout

    class FakeStdio:
        def __init__(self, *, server_params, timeout=None):
            self.server_params = server_params
            self.timeout = timeout

    fake_mcp_tool.McpToolset = FakeMcpToolset  # type: ignore[attr-defined]
    fake_session_mgr.StreamableHTTPConnectionParams = FakeStreamableHTTP  # type: ignore[attr-defined]
    fake_session_mgr.StdioConnectionParams = FakeStdio  # type: ignore[attr-defined]

    fake_google = ModuleType("google")
    fake_adk = ModuleType("google.adk")
    fake_tools = ModuleType("google.adk.tools")
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.adk", fake_adk)
    monkeypatch.setitem(sys.modules, "google.adk.tools", fake_tools)
    monkeypatch.setitem(sys.modules, "google.adk.tools.mcp_tool", fake_mcp_tool)
    monkeypatch.setitem(
        sys.modules, "google.adk.tools.mcp_tool.mcp_session_manager", fake_session_mgr
    )

    http_ts = create_adk_mcp_toolset(
        url="https://semlayer.internal/mcp",
        bearer_token="jwt-123",
        headers={"X-Custom": "1"},
        timeout=30.0,
    )
    assert http_ts.connection_params.url == "https://semlayer.internal/mcp"
    assert http_ts.connection_params.headers == {
        "X-Custom": "1",
        "Authorization": "Bearer jwt-123",
    }
    assert http_ts.connection_params.timeout == 30.0

    stdio_ts = create_adk_mcp_toolset(
        command="uvx",
        args=("arth-semlayer", "serve", "--role", "finance"),
        env={"SEMLAYER_WAREHOUSE": "duckdb"},
    )
    assert stdio_ts.connection_params.server_params.command == "uvx"
    assert stdio_ts.connection_params.server_params.args == [
        "arth-semlayer",
        "serve",
        "--role",
        "finance",
    ]
    assert stdio_ts.connection_params.server_params.env["SEMLAYER_WAREHOUSE"] == "duckdb"
