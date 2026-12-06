# Streamable HTTP MCP & Server-Side Authentication

By default, `semlayer serve` runs over **stdio** for local desktop clients (`semlayer serve --role <role>`). For multi-user deployments (Cloud Run, Kubernetes, GKE, or remote Python/TypeScript agents), `arth-semlayer` serves a **Streamable HTTP MCP** endpoint (`/mcp`) with **per-request server-enforced caller roles**.

## Why Server-Bound Roles Matter

In multi-role local/eval mode (`semlayer serve` with no `--role`), agents pass `as_role` in MCP tool arguments. In production, trusting an LLM-supplied `as_role` parameter is unsafe: a prompt injection could instruct the agent to call `query_metric(metric="revenue", as_role="finance")`.

When server-side role binding is active (via `--role`, `--jwt-secret`, or `--role-header`):
1. The server extracts and verifies the caller's role **before** executing the MCP request and binds it to an async `contextvars.ContextVar`.
2. Agents **omit `as_role`** from tool calls.
3. Any non-empty `as_role` passed by an agent is **rejected immediately** (`role is bound by server; caller-supplied as_role is not accepted`).
4. Unauthenticated or invalid HTTP requests to `/mcp` fail closed with **HTTP `401 Unauthorized`**.

---

## Mode 1: HS256 Bearer JWT Authentication (Zero Extra Dependencies)

Start the Streamable HTTP server with a strong symmetric secret:

```bash
SEMLAYER_JWT_SECRET="your-256-bit-random-secret" \
  uv run semlayer serve --transport http --host 127.0.0.1 --port 8000
```

### Minting a Client Token (Python)

```python
import time
from semlayer.serve.auth import encode_hs256_jwt

token = encode_hs256_jwt(
    {
        "sub": "alice@company.com",
        "role": "finance",          # matches `--jwt-role-claim` (default: "role")
        "iss": "company-auth",      # optional: verified when SEMLAYER_JWT_ISSUER is set
        "aud": "arth-semlayer",     # optional: verified when SEMLAYER_JWT_AUDIENCE is set
        "exp": int(time.time()) + 3600,
    },
    secret="your-256-bit-random-secret",
)
```

### Enforced JWT Checks
- Header `alg` **must** equal `"HS256"` (`alg: none`, `RS256`, and other algorithms are rejected).
- Signature is verified in constant time via `hmac.compare_digest`.
- `exp` is **required** by default (pass `--allow-jwt-no-exp` or `jwt_require_exp: false` in `semlayer.yaml` only for controlled internal testing).
- `nbf`, `iss` (`SEMLAYER_JWT_ISSUER`), and `aud` (`SEMLAYER_JWT_AUDIENCE`) are validated when present/configured, with a 30-second clock-skew leeway.
- Nested claim paths are supported via `--jwt-role-claim` (for example, `--jwt-role-claim app_metadata.role`).

---

## Mode 2: Trusted Gateway / Cloud Run IAP Identity Headers

When running behind **Google Cloud Run IAM / Identity-Aware Proxy (IAP)**, **Envoy**, **Kong**, or an internal API gateway that terminates OIDC/OAuth (`RS256`/`ES256`), forward the verified identity header and map identities to `semlayer` roles in `semlayer.yaml`:

```yaml
# semlayer.yaml
mcp_transport: http
role_header: X-Goog-Authenticated-User-Email
gateway_secret_header: X-Semlayer-Gateway-Secret
role_map:
  alice@company.com: finance
  bob@company.com: eu_analyst
```

```bash
SEMLAYER_GATEWAY_SECRET="shared-secret-from-gateway" \
  uv run semlayer serve --transport http --host 0.0.0.0 --port 8080 \
  --allowed-hosts "arth-semlayer-mcp.internal,arth-semlayer-xyz.a.run.app"
```

- **GCP IAP compatibility:** Values formatted as `accounts.google.com:alice@company.com` automatically strip the `accounts.google.com:` prefix before looking up `role_map`.
- **Fail-closed mapping:** When `role_map` is non-empty, any authenticated user not listed in `role_map` is rejected with HTTP `401`.
- **Shared gateway secret (`--gateway-secret`):** Prevents direct container bypass if the network perimeter is misconfigured.

---

## Health Checks, Sessions & DNS Rebinding Protection

- **Readiness probe:** `GET /healthz` returns `200 {"status": "ok", "transport": "streamable-http", "auth_mode": "jwt|header|static|none"}` without requiring a token, suitable for Cloud Run / Kubernetes startup and liveness probes.
- **Stateless vs. stateful HTTP:** Stateless JSON mode is the default so horizontal auto-scaling works without sticky sessions. Pass `--stateful` if your client relies on server-held session state.
- **Host allowlisting (`--allowed-hosts` / `SEMLAYER_ALLOWED_HOSTS`):** On `127.0.0.1`, localhost DNS-rebinding protection is enabled automatically. On `0.0.0.0`, pass `--allowed-hosts "your-service.a.run.app"` to enforce strict `Host` header validation (`421 Misdirected Request` on mismatch).

---

## Defense-in-Depth with Google ADK (`semlayer.adk`)

When using Google ADK in Python, combine server-side role binding with `make_role_binding_callback`:

```python
from google.adk.agents import Agent
from semlayer.adk import create_adk_mcp_toolset, make_role_binding_callback

toolset = create_adk_mcp_toolset(
    url="https://arth-semlayer-xyz.a.run.app/mcp",
    bearer_token=user_jwt,
)

root_agent = Agent(
    model="gemini-flash-latest",
    name="analytics_agent",
    instruction="Answer using certified metrics only and cite name + version.",
    tools=[toolset],
    before_tool_callback=make_role_binding_callback(server_bound=True, strict=True),
)
```
