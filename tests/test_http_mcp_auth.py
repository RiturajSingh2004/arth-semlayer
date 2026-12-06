"""Extensive tests for Streamable HTTP MCP transport, JWT/header auth, Host security, and live TCP ClientSession."""
import asyncio
import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from semlayer.serve.auth import (
    AuthConfig,
    AuthError,
    encode_hs256_jwt,
    extract_role_from_headers,
    request_role,
    verify_hs256_jwt,
)
from semlayer.serve.mcp_server import build_http_app
from semlayer.serve.service import Refusal


def _mcp_post(client: TestClient, payload: dict, headers: dict | None = None):
    hdrs = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **(headers or {}),
    }
    return client.post("/mcp", json=payload, headers=hdrs)


def _extract_tool_json(resp) -> dict:
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "result" in body, body
    content = body["result"]["content"]
    assert content and content[0]["type"] == "text"
    return json.loads(content[0]["text"])


def test_hs256_jwt_roundtrip_and_exhaustive_security_rejections():
    secret = "super-secret-signing-key"
    now = 1_700_000_000
    tok = encode_hs256_jwt(
        {
            "sub": "alice",
            "role": "finance",
            "iss": "corp-sso",
            "aud": ["semlayer", "analytics"],
            "nbf": now - 10,
            "exp": now + 300,
        },
        secret,
    )
    claims = verify_hs256_jwt(
        tok, secret, issuer="corp-sso", audience="semlayer", require_exp=True, now=now
    )
    assert claims["role"] == "finance"

    with pytest.raises(AuthError, match="signature"):
        verify_hs256_jwt(tok, "wrong-secret", now=now)

    with pytest.raises(AuthError, match="expired"):
        verify_hs256_jwt(tok, secret, now=now + 400)

    with pytest.raises(AuthError, match="not yet valid"):
        verify_hs256_jwt(tok, secret, leeway=0, now=now - 60)

    with pytest.raises(AuthError, match="issuer"):
        verify_hs256_jwt(tok, secret, issuer="other-sso", now=now)

    with pytest.raises(AuthError, match="audience"):
        verify_hs256_jwt(tok, secret, audience="other-aud", now=now)

    # Missing exp claim rejected when require_exp=True, accepted when require_exp=False
    no_exp = encode_hs256_jwt({"role": "finance"}, secret)
    with pytest.raises(AuthError, match="missing required exp"):
        verify_hs256_jwt(no_exp, secret, require_exp=True, now=now)
    assert verify_hs256_jwt(no_exp, secret, require_exp=False, now=now)["role"] == "finance"

    # Boolean exp/nbf trap (`isinstance(True, int)` in Python!) must be rejected
    bool_exp = encode_hs256_jwt({"role": "finance", "exp": True}, secret)
    with pytest.raises(AuthError, match="invalid exp"):
        verify_hs256_jwt(bool_exp, secret, now=now)
    bool_nbf = encode_hs256_jwt({"role": "finance", "nbf": False}, secret)
    with pytest.raises(AuthError, match="invalid nbf"):
        verify_hs256_jwt(bool_nbf, secret, now=now)

    # Malformed structures & alg=none / RS256 confusion attempts
    for bad in ("onlyonepart", "two.parts", "a.b.c.d", " . . ", "!!!.@@@.###"):
        with pytest.raises(AuthError):
            verify_hs256_jwt(bad, secret, now=now)

    for bad_alg in ("none", "RS256", "HS512"):
        h_b64 = base64.urlsafe_b64encode(json.dumps({"alg": bad_alg}).encode()).rstrip(b"=").decode()
        p_b64 = base64.urlsafe_b64encode(b'{"role":"finance"}').rstrip(b"=").decode()
        with pytest.raises(AuthError, match="unsupported JWT algorithm"):
            verify_hs256_jwt(f"{h_b64}.{p_b64}.sig", secret, now=now)


def test_header_and_jwt_role_mapping_edge_cases():
    # IAP identity header + gateway secret + role_map
    auth = AuthConfig(
        role_header="X-Goog-Authenticated-User-Email",
        gateway_secret="gw-secret-123",
        role_map={"alice@corp.com": "finance", "bob@corp.com": "eu_analyst"},
    )
    role = extract_role_from_headers(
        {
            "x-goog-authenticated-user-email": "accounts.google.com:alice@corp.com",
            "x-semlayer-gateway-secret": "gw-secret-123",
        },
        auth,
    )
    assert role == "finance"

    with pytest.raises(AuthError, match="gateway secret"):
        extract_role_from_headers(
            {"x-goog-authenticated-user-email": "accounts.google.com:alice@corp.com"},
            auth,
        )

    with pytest.raises(AuthError, match="not mapped"):
        extract_role_from_headers(
            {
                "x-goog-authenticated-user-email": "accounts.google.com:eve@evil.com",
                "x-semlayer-gateway-secret": "gw-secret-123",
            },
            auth,
        )

    # Multi-group JWT claim: ambiguous without role_map, deterministic with role_map
    secret = "jwt-list-secret"
    tok = encode_hs256_jwt({"groups": ["employees", "finance-team"], "exp": 2_000_000_000}, secret)
    with pytest.raises(AuthError, match="ambiguous multi-role"):
        extract_role_from_headers(
            {"Authorization": f"Bearer {tok}"},
            AuthConfig(jwt_secret=secret, jwt_role_claim="groups"),
            now=1_700_000_000,
        )
    mapped = extract_role_from_headers(
        {"Authorization": f"Bearer {tok}"},
        AuthConfig(
            jwt_secret=secret,
            jwt_role_claim="groups",
            role_map={"finance-team": "finance"},
        ),
        now=1_700_000_000,
    )
    assert mapped == "finance"


def test_request_role_contextvar_blocks_as_role_spoofing(env):
    with request_role("eu_analyst"):
        eu = env.svc.query_metric("customer_count")
        assert eu["rows"][0][0] > 0
        with pytest.raises(Refusal, match="role is bound by server"):
            env.svc.query_metric("revenue", as_role="finance")
        with pytest.raises(Refusal, match="access denied"):
            env.svc.query_metric("revenue")
    fin = env.svc.query_metric("revenue", as_role="finance")
    assert fin["rows"][0][0] > 0


def test_streamable_http_mcp_jwt_header_and_host_rebinding_protection(env):
    secret = "test-jwt-secret-key"
    auth = AuthConfig(jwt_secret=secret, jwt_role_claim="app.role")
    app = build_http_app(env.svc, auth=auth, stateless=True, json_response=True, host="127.0.0.1")

    fin_tok = encode_hs256_jwt({"app": {"role": "finance"}, "exp": int(time.time()) + 300}, secret)
    eu_tok = encode_hs256_jwt({"app": {"role": "eu_analyst"}, "exp": int(time.time()) + 300}, secret)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/healthz").json() == {
            "status": "ok",
            "transport": "streamable-http",
            "auth_mode": "jwt",
        }
        # DNS rebinding attempt against 127.0.0.1 server is rejected with 421
        rebind = _mcp_post(
            client,
            {"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}},
            headers={"Authorization": f"Bearer {fin_tok}", "Host": "evil.attacker.com"},
        )
        assert rebind.status_code == 421

        # Missing Bearer token fails closed with 401
        unauth = _mcp_post(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        assert unauth.status_code == 401

        # Finance caller succeeds without passing as_role
        rev = _extract_tool_json(
            _mcp_post(
                client,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "query_metric", "arguments": {"metric": "revenue"}},
                },
                headers={"Authorization": f"Bearer {fin_tok}"},
            )
        )
        assert rev["metric"] == "revenue" and rev["rows"][0][0] > 0

        # eu_analyst prompt-injection escalation attempt (`as_role="finance"`) is refused
        eu_spoof = _extract_tool_json(
            _mcp_post(
                client,
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "query_metric",
                        "arguments": {"metric": "revenue", "as_role": "finance"},
                    },
                },
                headers={"Authorization": f"Bearer {eu_tok}"},
            )
        )
        assert "role is bound by server" in eu_spoof["error"]

    # Cloud Run `0.0.0.0` binding + explicit `allowed_hosts` allowlist
    cloud_app = build_http_app(
        env.svc,
        auth=AuthConfig(role_header="X-Semlayer-Role", gateway_secret="gw-ok"),
        stateless=True,
        json_response=True,
        host="0.0.0.0",
        allowed_hosts=["arth-semlayer.a.run.app"],
    )
    with TestClient(cloud_app, base_url="https://arth-semlayer.a.run.app") as c_ok:
        ok = _extract_tool_json(
            _mcp_post(
                c_ok,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "query_metric", "arguments": {"metric": "revenue"}},
                },
                headers={"X-Semlayer-Role": "finance", "X-Semlayer-Gateway-Secret": "gw-ok"},
            )
        )
        assert ok["metric"] == "revenue"
        blocked = _mcp_post(
            c_ok,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            headers={
                "Host": "spoofed.host.example",
                "X-Semlayer-Role": "finance",
                "X-Semlayer-Gateway-Secret": "gw-ok",
            },
        )
        assert blocked.status_code == 421


def test_live_cli_streamable_http_with_real_mcp_client_session(env):
    """Spawn `semlayer serve --transport http` as a live subprocess and connect via real MCP ClientSession."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    secret = "live-subprocess-jwt-secret"
    proc_env = {
        **os.environ,
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "SEMLAYER_JWT_SECRET": secret,
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "semlayer.cli",
            "--config",
            str(env.cfgfile),
            "serve",
            "--transport",
            "http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=proc_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        deadline = time.time() + 12
        while time.time() < deadline:
            try:
                with opener.open(f"{base}/healthz", timeout=1) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            stderr_out = (proc.stderr.read() or b"").decode(errors="replace") if proc.poll() is not None else ""
            raise AssertionError(f"HTTP MCP server did not become ready in 12s: {stderr_out}")

        # Unauthenticated HTTP POST to /mcp returns 401
        req = urllib.request.Request(
            f"{base}/mcp",
            data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            opener.open(req, timeout=3)
        assert exc_info.value.code == 401

        fin_tok = encode_hs256_jwt({"role": "finance", "exp": int(time.time()) + 300}, secret)
        eu_tok = encode_hs256_jwt({"role": "eu_analyst", "exp": int(time.time()) + 300}, secret)

        async def _run_mcp_sessions():
            async with (
                create_mcp_http_client(headers={"Authorization": f"Bearer {fin_tok}"}) as hc,
                streamable_http_client(f"{base}/mcp", http_client=hc) as fin_streams,
            ):
                read, write, *_ = fin_streams
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    names = {t.name for t in getattr(tools, "tools", tools)}
                    assert "query_metric" in names and "query_metrics" in names
                    res = await session.call_tool("query_metric", {"metric": "revenue"})
                    data = json.loads(res.content[0].text)
                    assert data["metric"] == "revenue" and data["rows"][0][0] > 0

            async with (
                create_mcp_http_client(headers={"Authorization": f"Bearer {eu_tok}"}) as hc_eu,
                streamable_http_client(f"{base}/mcp", http_client=hc_eu) as eu_streams,
            ):
                read_eu, write_eu, *_ = eu_streams
                async with ClientSession(read_eu, write_eu) as session_eu:
                    await session_eu.initialize()
                    denied = await session_eu.call_tool("query_metric", {"metric": "revenue"})
                    assert "access denied" in json.loads(denied.content[0].text)["error"]
                    spoof = await session_eu.call_tool(
                        "query_metric", {"metric": "revenue", "as_role": "finance"}
                    )
                    assert "role is bound by server" in json.loads(spoof.content[0].text)["error"]

        old_no_proxy = os.environ.get("NO_PROXY")
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        try:
            asyncio.run(_run_mcp_sessions())
        finally:
            if old_no_proxy is None:
                os.environ.pop("NO_PROXY", None)
            else:
                os.environ["NO_PROXY"] = old_no_proxy
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
