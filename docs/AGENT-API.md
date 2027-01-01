# Townlight Records Agent API & Discovery Guide

Townlight Records implements the [ForkCommons Agent-Ready Standard v1.0](https://github.com/forkcommons/.github/blob/main/docs/AGENT-READY-STANDARD.md).

- **Tagged Windows release `townlight-windows-v1.13.0.3` (`1.13.0.3`):** Level 1. `install-manifest.json` describes the signed `Townlight-Windows-x64-1.13.0.3.msi`, its `SHA256SUMS-Windows-1.13.0.3.txt`, silent installation, headless bootstrap, and the `/health` probe. The Windows 1.13.0.3 MSI ships Townlight Records 1.8.3 with Townlight Core 1.3.0.dev4.
- **Unreleased `master` (Townlight Records 1.8.3 + Townlight Core 1.3.0.dev7):** Level 3. Adds runtime discovery endpoints (`/robots.txt`, `/llms.txt`, `/api/v1/public/openapi.json`), operator-managed public-agent policy and rate limits, scoped delegated Bearer tokens, the `POST /api/v1/agent/mcp` JSON-RPC endpoint, and the persisted agent audit log.

> **Operator control surface status on unreleased `master`:** The Level 3 operator controls are exposed as authenticated administrator API routes (`/api/v1/agent/policy`, `/api/v1/agent/tokens`, `DELETE /api/v1/agent/tokens/{id}`, `/api/v1/agent/audit`) secured by the existing Townlight Records administrator session (`UserRole.ADMIN`). A dedicated Agent Access UI panel or CLI command is pending; the API routes are the complete control surface today.

## Default Operator Policy

| Control | Default | Environment Variable | Invalid/Typo Behavior |
| :--- | :--- | :--- | :--- |
| Public live-agent read access (`ai-input`) | **ON** (`true`) | `TOWNLIGHT_RECORDS_PUBLIC_AGENTS_ENABLED` | Fails closed to `false` (warning logged) |
| AI model training crawlers (`ai-train`) | **OFF** (`false`) | `TOWNLIGHT_RECORDS_AI_TRAINING_ALLOWED` | Fails closed to `false` (warning logged) |
| Delegated operator agents (Bearer + MCP) | **OFF** (`false`) | `TOWNLIGHT_RECORDS_DELEGATED_AGENTS_ENABLED` | Fails closed to `false` (warning logged) |
| Public/MCP rate limit (per client IP or token/min) | `60` (`1..=600`) | `TOWNLIGHT_RECORDS_AGENT_RATE_LIMIT_PER_MINUTE` | Falls back to `60` (warning logged) |
| Agent Access sidecar path | Platform default (see below) | `TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH` | Overrides profile/testing defaults |

The sidecar path resolves in this order: `TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH`, `desktop_profile_root/agent-access/townlight-records.json`, `TOWNLIGHT_PROFILE_ROOT/agent-access/townlight-records.json`, a per-process temporary file when `TESTING=1`, `%LOCALAPPDATA%\CivicSuite\agent-access\townlight-records.json` on Windows, and `~/.local/state/townlight/agent-access/townlight-records.json` on Linux/macOS. A corrupt sidecar is quarantined (`*.corrupt.<timestamp>`) and fails closed (`public_agents_enabled=false`, `delegated_agents_enabled=false`, `ai_training_allowed=false`). Environment variables seed the policy when the sidecar is first created; once the settings file exists, policy values saved in the file win over environment variables.

## Runtime Discovery Endpoints (unreleased `master`)

| Method & Path | Purpose |
| :--- | :--- |
| `GET/HEAD /health` | JSON liveness probe (`{"status":"ok","version":"1.8.3"}`); always available |
| `GET/HEAD /robots.txt` | Crawler rules with `Content-Signal` matching active policy and `Allow` before `Disallow`; always available |
| `GET/HEAD /llms.txt` | Plain-Markdown overview, public routes, operator controls, and human-only gates (`403 public_agents_disabled` when off) |
| `GET/HEAD /api/v1/public/openapi.json` | Filtered OpenAPI 3.1 schema containing only public GET routes (`/health`, `/api/v1/public/portal-mode`), with security schemes and requirements stripped (`403` when off) |
| `GET/HEAD /api/v1/public/portal-mode` | Current portal posture (`{"mode":"private"}` or `{"mode":"public"}`), enforced by the public-agent policy switch and rate limit |

The web frontend continues to read `GET /config/portal-mode`; that route is not governed by the agent policy switch or public agent rate limit, so residents keep working normally when public agent access is turned off. Exceeding the per-minute sliding-window limit returns HTTP `429 Too Many Requests` with a `Retry-After` header and `{"error":{"code":"public_rate_limited",...}}`. `/health` is exempt from the public rate limit. When public agent access is off, `/llms.txt`, `/api/v1/public/openapi.json`, and `/api/v1/public/portal-mode` return `403 public_agents_disabled`; `/robots.txt` stays available with `Content-Signal: search=no, ai-input=no, ai-train=no` and `Disallow: /`; `/health` stays available.

## Level 3 Delegated Agent Access (Operator-Controlled, Default Off)

1. An authenticated human administrator enables delegated access with `PUT /api/v1/agent/policy` (`{"delegated_agents_enabled": true}`).
2. The administrator mints a scoped token with `POST /api/v1/agent/tokens` (`{"name": "...", "scopes": ["read"]}`, optional `ttl_seconds`). The plaintext `tl_agent_<id>.<secret>` token is returned once; only its SHA-256 hash is persisted.
3. The agent calls `POST /api/v1/agent/mcp` with `Authorization: Bearer tl_agent_...` using JSON-RPC 2.0 (`initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`).

Available MCP tools (all require the `read` scope):

| Tool | Description |
| :--- | :--- |
| `records_health` | Return Townlight Records health status and version. |
| `records_portal_mode` | Return the configured portal posture (`public` or `private`). |

Every authenticated MCP call is recorded in the bounded persisted audit log (`GET /api/v1/agent/audit`) with `token_id`, `token_name`, `method`, `path_or_tool`, `outcome`, and `status_code`. `ping` calls update in-memory counters only and never evict tool-read audit entries. Revoking a token with `DELETE /api/v1/agent/tokens/{id}` immediately rejects further calls with `401 agent_token_revoked`.

## Human-Only Gates

The following routes are blocked for delegated `tl_agent_...` Bearer tokens with `403` (`This operation requires a human operator session.`), even when delegated access is enabled:

- Records request creation, review, approval, release, and publication actions (`/requests/*`, `/documents/*`, `/search/*`, `/datasources/*`, `/exemptions/*`, `/analytics/*`, `/notifications/*`, `/city-profile/*`, `/onboarding/*`, `/catalog/*`, `/departments/*`, `/public/*`, `/desktop/*`)
- Agent Access policy, token, and audit administration (`/api/v1/agent/policy`, `/api/v1/agent/tokens`, `/api/v1/agent/audit`)
- Staff sign-in, user, role, department, service-account, and data-source administration (`/auth/*`, `/users/*`, `/admin/*`, `/audit/*`, `/service-accounts/*`)
- Staff API documentation pages (`/openapi.json`, `/docs`, `/redoc`) are open to people without sign-in but are blocked for agent Bearer tokens.

Path checks strip a configured `root_path` prefix and trailing newline characters before matching, so mounted deployments and `%0A`-suffixed paths cannot bypass the public-agent policy, rate limit, or human-only gate. Discovery/health paths (`/health`, `/robots.txt`, `/llms.txt`, `/api/v1/public/openapi.json`, `/api/v1/public/portal-mode`) remain reachable with an agent Bearer token; the MCP endpoint `/api/v1/agent/mcp` handles its own Bearer authentication. The web frontend boot route `/config/portal-mode` is not an agent discovery route and is blocked for agent Bearer tokens; residents' browsers do not send `tl_agent_...` tokens and continue to use it normally.

## Verifying Locally

```bash
python <forkcommons-.github>/tools/forkcommons-agent-check/agent_check.py verify-manifest install-manifest.json
python <forkcommons-.github>/tools/forkcommons-agent-check/agent_check.py verify-live http://127.0.0.1:8000 --require-level 2 --public-openapi-path /api/v1/public/openapi.json
```
