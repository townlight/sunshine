"""ForkCommons Agent-Ready Standard v1.0 tests for Townlight Records.

These tests run without PostgreSQL: they mount the real FastAPI app, stub the
audit middleware's database session, and override the operator dependency.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from townlight_core.agent_ready import load_policy_from_env

from townlight_records.agent_ready import (
    DISCOVERY_EXEMPT_PATHS,
    ENV_PREFIX,
    require_agent_operator,
    resolve_agent_access_path,
)
from townlight_records.audit import middleware as audit_middleware
from townlight_records.auth import dependencies as auth_dependencies
from townlight_records.config import APP_VERSION, settings
from townlight_records.main import create_app
from townlight_records.models.user import User, UserRole

ROOT = Path(os.environ.get("TOWNLIGHT_RECORDS_REPO_ROOT", Path(__file__).resolve().parents[2]))

CORE_ROUTE_PATHS = frozenset(
    {
        "/robots.txt",
        "/llms.txt",
        "/api/v1/public/openapi.json",
        "/api/v1/agent/policy",
        "/api/v1/agent/tokens",
        "/api/v1/agent/tokens/{token_id}",
        "/api/v1/agent/audit",
        "/api/v1/agent/mcp",
    }
)


def _no_database():
    raise RuntimeError("database access is disabled in Agent-Ready unit tests")


@pytest.fixture
def agent_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sidecar = tmp_path / "agent-access.json"
    monkeypatch.setenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", str(sidecar))
    monkeypatch.setattr(audit_middleware, "async_session_maker", _no_database)
    app = create_app()
    app.dependency_overrides[require_agent_operator] = lambda: "admin@example.gov"
    return app, sidecar


@pytest.fixture
async def agent_client(agent_app):
    app, sidecar = agent_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, sidecar


def _route_paths(app) -> set[str]:
    return set(app.openapi()["paths"]) | set(CORE_ROUTE_PATHS)


def _iter_routes(app):
    """Yield (path, methods) for every route, including included routers."""
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route.path, route.methods or set()
        elif hasattr(route, "effective_route_contexts"):
            for ctx in route.effective_route_contexts():
                yield ctx.path, ctx.methods or set()
        elif getattr(route, "methods", None) is not None:
            yield route.path, route.methods or set()


def _llms_paths(text: str) -> set[str]:
    found = re.findall(r"`(?:GET |POST |PUT |DELETE |PATCH )?(/[^`\s]+)`", text)
    return {p.replace("{id}", "{token_id}") for p in found}


@pytest.mark.asyncio
async def test_discovery_documents_and_public_openapi(agent_client):
    client, _ = agent_client

    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "version": APP_VERSION}

    robots = await client.get("/robots.txt")
    assert robots.status_code == 200
    robots_text = robots.text
    assert "Content-Signal: search=yes, ai-input=yes, ai-train=no" in robots_text
    assert robots_text.index("Allow: ") < robots_text.index("Disallow: ")
    assert "Allow: /api/v1/public/" in robots_text
    assert "Allow: /health" in robots_text
    assert "Disallow: /api/v1/agent/" in robots_text
    assert "Disallow: /requests/" in robots_text
    assert "Disallow: /exemptions/" in robots_text
    assert "Disallow: /analytics/" in robots_text
    assert "Disallow: /departments/" in robots_text
    assert "Disallow: /desktop/" in robots_text
    assert "Disallow: /config/portal-mode" in robots_text
    assert "/api/staff/" not in robots_text
    assert "/api/admin/" not in robots_text

    llms = await client.get("/llms.txt")
    assert llms.status_code == 200
    assert "# Townlight Records" in llms.text
    assert f"Version: {APP_VERSION}" in llms.text
    assert "/api/v1/public/openapi.json" in llms.text
    assert "/api/v1/public/portal-mode" in llms.text
    assert "/api/v1/agent/mcp" in llms.text
    assert "Human-Only Gates" in llms.text
    assert "host module supplies operator UI controls" not in llms.text
    assert "API-only" in llms.text
    assert "dedicated UI/CLI pending" in llms.text

    public_openapi = await client.get("/api/v1/public/openapi.json")
    assert public_openapi.status_code == 200
    spec = public_openapi.json()
    assert set(spec["paths"]) == {"/health", "/api/v1/public/portal-mode"}
    assert "securitySchemes" not in spec.get("components", {})
    for path_item in spec["paths"].values():
        for operation in path_item.values():
            assert "security" not in operation
    assert "/api/v1/agent/policy" not in spec["paths"]
    assert "/requests" not in spec["paths"]
    assert "/config/portal-mode" not in spec["paths"]
    assert "/auth/jwt/login" not in spec["paths"]
    assert "/admin/users" not in spec["paths"]


@pytest.mark.asyncio
async def test_route_truth_runtime_and_static_llms(agent_app, agent_client):
    app, _ = agent_app
    client, _ = agent_client
    routes = _route_paths(app)

    runtime_llms = (await client.get("/llms.txt")).text
    runtime_paths = _llms_paths(runtime_llms)
    assert "/health" in runtime_paths
    assert "/api/v1/public/portal-mode" in runtime_paths
    assert "/api/v1/public/openapi.json" in runtime_paths
    assert "/api/v1/agent/mcp" in runtime_paths
    missing_runtime = sorted(p for p in runtime_paths if p not in routes)
    assert missing_runtime == []

    static_llms_path = ROOT / "docs" / "llms.txt"
    assert static_llms_path.is_file(), "docs/llms.txt must be published"
    static_text = static_llms_path.read_text(encoding="utf-8")
    assert "# Townlight Records" in static_text
    assert f"Version: {APP_VERSION}" in static_text
    static_paths = _llms_paths(static_text)
    assert "/health" in static_paths
    assert "/api/v1/public/portal-mode" in static_paths
    assert "/api/v1/public/openapi.json" in static_paths
    assert "/api/v1/agent/mcp" in static_paths
    missing_static = sorted(p for p in static_paths if p not in routes)
    assert missing_static == []

    agent_api = (ROOT / "docs" / "AGENT-API.md").read_text(encoding="utf-8")
    assert "/api/v1/public/portal-mode" in agent_api
    assert "/api/v1/agent/mcp" in agent_api


@pytest.mark.asyncio
async def test_public_agents_disabled_blocks_public_routes_keeps_health_operator_and_residents(
    agent_client,
):
    client, _ = agent_client

    off = await client.put("/api/v1/agent/policy", json={"public_agents_enabled": False})
    assert off.status_code == 200
    assert off.json()["public_agents_enabled"] is False

    portal = await client.get("/api/v1/public/portal-mode")
    assert portal.status_code == 403
    assert portal.json()["error"]["code"] == "public_agents_disabled"

    llms = await client.get("/llms.txt")
    assert llms.status_code == 403
    assert llms.json()["error"]["code"] == "public_agents_disabled"

    public_openapi = await client.get("/api/v1/public/openapi.json")
    assert public_openapi.status_code == 403
    assert public_openapi.json()["error"]["code"] == "public_agents_disabled"

    robots = await client.get("/robots.txt")
    assert robots.status_code == 200
    assert "search=no, ai-input=no, ai-train=no" in robots.text
    assert "Disallow: /" in robots.text

    assert (await client.get("/health")).status_code == 200
    policy = await client.get("/api/v1/agent/policy")
    assert policy.status_code == 200
    assert policy.json()["public_agents_enabled"] is False

    # Residents' web frontend boot route is outside agent policy.
    resident_portal = await client.get("/config/portal-mode")
    assert resident_portal.status_code == 200
    assert resident_portal.json() == {"mode": settings.portal_mode}

    # Agent Bearer tokens are still blocked on the web frontend boot route.
    agent_headers = {"Authorization": "Bearer tl_agent_fake.secret"}
    blocked_resident_route = await client.get("/config/portal-mode", headers=agent_headers)
    assert blocked_resident_route.status_code == 403
    blocked_public = await client.get("/api/v1/public/portal-mode", headers=agent_headers)
    assert blocked_public.status_code == 403
    assert blocked_public.json()["error"]["code"] == "public_agents_disabled"

    on = await client.put("/api/v1/agent/policy", json={"public_agents_enabled": True})
    assert on.status_code == 200
    assert (await client.get("/api/v1/public/portal-mode")).status_code == 200
    assert (
        await client.get("/api/v1/public/portal-mode", headers=agent_headers)
    ).status_code == 200


@pytest.mark.asyncio
async def test_human_only_gate_blocks_agent_bearer_tokens_on_every_non_exempt_route(
    agent_app, agent_client
):
    app, _ = agent_app
    client, _ = agent_client
    agent_headers = {"Authorization": "Bearer tl_agent_fake.secret"}

    for path, method, kwargs in (
        ("/requests", "GET", {}),
        ("/auth/jwt/login", "POST", {"data": {"username": "a@b.c", "password": "x"}}),
        ("/openapi.json", "GET", {}),
        ("/docs", "GET", {}),
        ("/api/v1/agent/policy", "GET", {}),
        ("/api/v1/agent/tokens", "GET", {}),
        ("/api/v1/agent/audit", "GET", {}),
        ("/config/portal-mode", "GET", {}),
    ):
        response = await client.request(method, path, headers=agent_headers, **kwargs)
        assert response.status_code == 403, f"{method} {path} returned {response.status_code}"

    # Loop over every non-exempt app route so a future route cannot silently
    # bypass the human-only gate.
    checked = 0
    for path, methods in _iter_routes(app):
        if path in DISCOVERY_EXEMPT_PATHS:
            continue
        if path == "/api/v1/agent" or path.startswith("/api/v1/agent/"):
            continue
        concrete = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
        for method in sorted(methods):
            if method in {"HEAD", "OPTIONS"}:
                continue
            response = await client.request(method, concrete, headers=agent_headers)
            assert response.status_code == 403, (
                f"{method} {path} returned {response.status_code} with an agent Bearer token"
            )
            checked += 1
    assert checked >= 20

    for path in sorted(DISCOVERY_EXEMPT_PATHS):
        response = await client.get(path, headers=agent_headers)
        assert response.status_code == 200, f"{path} returned {response.status_code}"


@pytest.mark.asyncio
async def test_public_rate_limit_returns_429_and_retry_after_and_residents_unaffected(
    agent_client,
):
    client, _ = agent_client
    limited = await client.put("/api/v1/agent/policy", json={"rate_limit_per_minute": 1})
    assert limited.status_code == 200

    first = await client.get("/api/v1/public/portal-mode")
    assert first.status_code == 200
    second = await client.get("/api/v1/public/portal-mode")
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) >= 1
    assert second.json()["error"]["code"] == "public_rate_limited"

    # /health is exempt from the public rate limit.
    assert (await client.get("/health")).status_code == 200

    # Residents' web frontend boot route is not rate-limited by agent policy.
    for _ in range(3):
        resident_portal = await client.get("/config/portal-mode")
        assert resident_portal.status_code == 200


@pytest.mark.asyncio
async def test_real_admin_lock_requires_admin_session(tmp_path, monkeypatch):
    sidecar = tmp_path / "agent-access.json"
    monkeypatch.setenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", str(sidecar))
    monkeypatch.setattr(audit_middleware, "async_session_maker", _no_database)
    app = create_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # No login at all.
        app.dependency_overrides[auth_dependencies._optional_current_active_user] = lambda: None
        no_login = await client.get("/api/v1/agent/policy")
        assert no_login.status_code == 401

        # Authenticated non-admin staff user.
        staff = User(
            email="staff@example.gov",
            role=UserRole.STAFF,
            must_change_password=False,
            is_active=True,
        )
        app.dependency_overrides[auth_dependencies._optional_current_active_user] = lambda: staff
        non_admin = await client.get("/api/v1/agent/policy")
        assert non_admin.status_code == 403

        # Authenticated administrator.
        admin = User(
            email="admin@example.gov",
            role=UserRole.ADMIN,
            must_change_password=False,
            is_active=True,
        )
        app.dependency_overrides[auth_dependencies._optional_current_active_user] = lambda: admin
        allowed = await client.get("/api/v1/agent/policy")
        assert allowed.status_code == 200
        assert allowed.json()["public_agents_enabled"] is True
        created = await client.post(
            "/api/v1/agent/tokens",
            json={"name": "admin-created", "scopes": ["read"]},
        )
        assert created.status_code == 201


@pytest.mark.asyncio
async def test_env_settings_apply_through_create_app_and_file_wins(tmp_path, monkeypatch):
    sidecar = tmp_path / "agent-access.json"
    monkeypatch.setenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", str(sidecar))
    monkeypatch.setattr(audit_middleware, "async_session_maker", _no_database)
    monkeypatch.setenv(f"{ENV_PREFIX}_PUBLIC_AGENTS_ENABLED", "false")
    monkeypatch.setenv(f"{ENV_PREFIX}_AI_TRAINING_ALLOWED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_DELEGATED_AGENTS_ENABLED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_AGENT_RATE_LIMIT_PER_MINUTE", "5")

    app = create_app()
    policy = app.state.agent_access_store.policy()
    assert policy.public_agents_enabled is False
    assert policy.ai_training_allowed is True
    assert policy.delegated_agents_enabled is True
    assert policy.rate_limit_per_minute == 5

    app.dependency_overrides[require_agent_operator] = lambda: "admin@example.gov"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/public/portal-mode")).status_code == 403
        updated = await client.put(
            "/api/v1/agent/policy",
            json={
                "public_agents_enabled": False,
                "ai_training_allowed": False,
                "delegated_agents_enabled": False,
                "rate_limit_per_minute": 7,
            },
        )
        assert updated.status_code == 200

    # Once the settings file exists, environment variables do not override it.
    monkeypatch.setenv(f"{ENV_PREFIX}_PUBLIC_AGENTS_ENABLED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_AI_TRAINING_ALLOWED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_DELEGATED_AGENTS_ENABLED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_AGENT_RATE_LIMIT_PER_MINUTE", "99")
    reloaded = create_app()
    reloaded_policy = reloaded.state.agent_access_store.policy()
    assert reloaded_policy.public_agents_enabled is False
    assert reloaded_policy.ai_training_allowed is False
    assert reloaded_policy.delegated_agents_enabled is False
    assert reloaded_policy.rate_limit_per_minute == 7


@pytest.mark.asyncio
async def test_rejected_mcp_calls_do_not_open_audit_db_sessions(tmp_path, monkeypatch):
    sidecar = tmp_path / "agent-access.json"
    monkeypatch.setenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", str(sidecar))
    opened = {"count": 0}

    def _counting_session_maker():
        opened["count"] += 1
        raise RuntimeError("database access is disabled in Agent-Ready unit tests")

    monkeypatch.setattr(audit_middleware, "async_session_maker", _counting_session_maker)
    app = create_app()
    app.dependency_overrides[auth_dependencies._optional_current_active_user] = lambda: None

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for _ in range(40):
            response = await client.post(
                "/api/v1/agent/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert response.status_code in {401, 403}
        for _ in range(5):
            response = await client.post(
                "/api/v1/agent/mcp",
                headers={"Authorization": "Bearer tl_agent_bad.secret"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert response.status_code in {401, 403}
        assert (await client.get("/api/v1/agent/policy")).status_code == 401
    assert opened["count"] == 0


@pytest.mark.asyncio
async def test_delegated_mcp_disabled_by_default(agent_client):
    client, _ = agent_client
    created = await client.post(
        "/api/v1/agent/tokens",
        json={"name": "records-agent", "scopes": ["read"]},
    )
    assert created.status_code == 201
    bearer = created.json()["bearer_token"]
    response = await client.post(
        "/api/v1/agent/mcp",
        headers={"Authorization": f"Bearer {bearer}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "delegated_agents_disabled"


@pytest.mark.asyncio
async def test_delegated_mcp_lifecycle_audit_and_revocation(agent_client):
    client, _ = agent_client
    assert (
        await client.post("/api/v1/agent/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    ).status_code == 403

    enabled = await client.put("/api/v1/agent/policy", json={"delegated_agents_enabled": True})
    assert enabled.status_code == 200

    created = await client.post(
        "/api/v1/agent/tokens",
        json={"name": "records-agent", "scopes": ["read"]},
    )
    assert created.status_code == 201
    token = created.json()["token"]
    bearer = created.json()["bearer_token"]
    headers = {"Authorization": f"Bearer {bearer}"}

    invalid_scope = await client.post(
        "/api/v1/agent/tokens",
        json={"name": "bad-scope", "scopes": ["write"]},
    )
    assert invalid_scope.status_code == 422

    init = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    )
    assert init.status_code == 200
    assert init.json()["result"]["serverInfo"] == {
        "name": "Townlight Records",
        "version": APP_VERSION,
    }
    assert init.json()["result"]["protocolVersion"]

    notified = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert notified.status_code == 202

    listed = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert listed.status_code == 200
    assert [tool["name"] for tool in listed.json()["result"]["tools"]] == [
        "records_health",
        "records_portal_mode",
    ]

    health_call = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "records_health"},
        },
    )
    assert health_call.status_code == 200
    assert health_call.json()["result"]["isError"] is False
    health_payload = json.loads(health_call.json()["result"]["content"][0]["text"])
    assert health_payload == {"status": "ok", "version": APP_VERSION}

    mode_call = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "records_portal_mode"},
        },
    )
    assert mode_call.status_code == 200
    assert mode_call.json()["result"]["isError"] is False
    mode_payload = json.loads(mode_call.json()["result"]["content"][0]["text"])
    assert mode_payload == {"mode": settings.portal_mode}

    unknown = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "missing_tool"},
        },
    )
    assert unknown.status_code == 200
    assert unknown.json()["error"]["code"] == -32602

    invalid_json = await client.post(
        "/api/v1/agent/mcp",
        headers={**headers, "Content-Type": "application/json"},
        content=b"{not json",
    )
    assert invalid_json.status_code == 400
    assert invalid_json.json()["error"]["code"] == -32700

    for idx in range(5):
        ping = await client.post(
            "/api/v1/agent/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 100 + idx, "method": "ping"},
        )
        assert ping.status_code == 200

    audit = await client.get("/api/v1/agent/audit")
    assert audit.status_code == 200
    snapshot = audit.json()
    assert snapshot["ping_count"] == 5
    entries = snapshot["entries"]
    by_target = {}
    for entry in entries:
        by_target.setdefault(entry["path_or_tool"], entry)
        assert entry["token_id"] == token["id"]
        assert entry["token_name"] == "records-agent"
        assert entry["method"] == "POST"
    assert by_target["mcp:initialize"]["outcome"] == "ok"
    assert by_target["mcp:initialize"]["status_code"] == 200
    assert by_target["mcp:notifications/initialized"]["status_code"] == 202
    assert by_target["mcp:tools/list"]["status_code"] == 200
    assert by_target["mcp:tool:records_health"]["outcome"] == "ok"
    assert by_target["mcp:tool:records_health"]["status_code"] == 200
    assert by_target["mcp:tool:records_portal_mode"]["outcome"] == "ok"
    assert by_target["mcp:tool:missing_tool"]["outcome"] == "unknown_tool"
    assert by_target["mcp:invalid_json"]["outcome"] == "parse_error"
    assert by_target["mcp:invalid_json"]["status_code"] == 400

    revoked = await client.delete(f"/api/v1/agent/tokens/{token['id']}")
    assert revoked.status_code == 200
    after_revoke = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 6, "method": "ping"},
    )
    assert after_revoke.status_code == 401
    assert after_revoke.json()["error"]["code"] == "agent_token_revoked"

    tokens = (await client.get("/api/v1/agent/tokens")).json()["tokens"]
    listed_token = next(item for item in tokens if item["id"] == token["id"])
    assert listed_token["revoked_at_unix_ms"] is not None
    assert bearer not in json.dumps(tokens)
    final_audit = (await client.get("/api/v1/agent/audit")).json()
    assert final_audit["rejected_summary"]["revoked_401"] >= 1


@pytest.mark.asyncio
async def test_delegated_mcp_token_rate_limit(agent_client):
    client, _ = agent_client
    await client.put(
        "/api/v1/agent/policy",
        json={"delegated_agents_enabled": True, "rate_limit_per_minute": 1},
    )
    created = await client.post(
        "/api/v1/agent/tokens",
        json={"name": "rate-limited-agent", "scopes": ["read"]},
    )
    headers = {"Authorization": f"Bearer {created.json()['bearer_token']}"}
    first = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
    )
    assert first.status_code == 200
    second = await client.post(
        "/api/v1/agent/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
    )
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) >= 1
    assert second.json()["error"]["code"] == "agent_rate_limited"


def test_env_typos_fail_closed_and_invalid_rate_limit_resets(monkeypatch):
    monkeypatch.setenv(f"{ENV_PREFIX}_PUBLIC_AGENTS_ENABLED", "flase")
    monkeypatch.setenv(f"{ENV_PREFIX}_AI_TRAINING_ALLOWED", "yes please")
    monkeypatch.setenv(f"{ENV_PREFIX}_DELEGATED_AGENTS_ENABLED", "ture")
    monkeypatch.setenv(f"{ENV_PREFIX}_AGENT_RATE_LIMIT_PER_MINUTE", "not-a-number")
    policy = load_policy_from_env(ENV_PREFIX)
    assert policy.public_agents_enabled is False
    assert policy.ai_training_allowed is False
    assert policy.delegated_agents_enabled is False
    assert policy.rate_limit_per_minute == 60

    monkeypatch.setenv(f"{ENV_PREFIX}_PUBLIC_AGENTS_ENABLED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_AGENT_RATE_LIMIT_PER_MINUTE", "0")
    assert load_policy_from_env(ENV_PREFIX).rate_limit_per_minute == 60
    monkeypatch.setenv(f"{ENV_PREFIX}_AGENT_RATE_LIMIT_PER_MINUTE", "9999")
    assert load_policy_from_env(ENV_PREFIX).rate_limit_per_minute == 60
    monkeypatch.setenv(f"{ENV_PREFIX}_AGENT_RATE_LIMIT_PER_MINUTE", "5")
    assert load_policy_from_env(ENV_PREFIX).rate_limit_per_minute == 5


@pytest.mark.asyncio
async def test_corrupt_sidecar_quarantines_and_fails_closed(tmp_path, monkeypatch):
    sidecar = tmp_path / "agent-access.json"
    sidecar.write_text("{corrupt json", encoding="utf-8")
    monkeypatch.setenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", str(sidecar))
    monkeypatch.setattr(audit_middleware, "async_session_maker", _no_database)
    app = create_app()
    app.dependency_overrides[require_agent_operator] = lambda: "admin@example.gov"

    backups = list(tmp_path.glob("agent-access.json.corrupt.*"))
    assert len(backups) == 1

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        robots = await client.get("/robots.txt")
        assert robots.status_code == 200
        assert "search=no, ai-input=no, ai-train=no" in robots.text
        assert "Disallow: /" in robots.text
        portal = await client.get("/api/v1/public/portal-mode")
        assert portal.status_code == 403
        assert portal.json()["error"]["code"] == "public_agents_disabled"
        assert (await client.get("/config/portal-mode")).status_code == 200
        llms = await client.get("/llms.txt")
        assert llms.status_code == 403


def test_resolve_agent_access_path_precedence(tmp_path, monkeypatch):
    override = tmp_path / "override.json"
    monkeypatch.setenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", str(override))
    assert resolve_agent_access_path(tmp_path / "desktop") == override

    monkeypatch.delenv("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", raising=False)
    desktop = tmp_path / "desktop"
    assert resolve_agent_access_path(desktop) == desktop / "agent-access" / "townlight-records.json"

    profile = tmp_path / "profile"
    monkeypatch.setenv("TOWNLIGHT_PROFILE_ROOT", str(profile))
    assert resolve_agent_access_path() == profile / "agent-access" / "townlight-records.json"

    monkeypatch.delenv("TOWNLIGHT_PROFILE_ROOT", raising=False)
    testing_path = resolve_agent_access_path()
    assert "townlight-agent-access" in testing_path.parts
    assert testing_path.name.startswith("townlight-records-")
    assert resolve_agent_access_path() != testing_path


def test_docker_compose_persists_agent_access_and_passes_policy():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "agent_access:/data/agent-access" in compose
    assert "TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH: /data/agent-access/townlight-records.json" in compose
    for env_name in (
        "TOWNLIGHT_RECORDS_PUBLIC_AGENTS_ENABLED",
        "TOWNLIGHT_RECORDS_AI_TRAINING_ALLOWED",
        "TOWNLIGHT_RECORDS_DELEGATED_AGENTS_ENABLED",
        "TOWNLIGHT_RECORDS_AGENT_RATE_LIMIT_PER_MINUTE",
    ):
        assert env_name in compose
    assert "ipv4_address: ${TOWNLIGHT_RECORDS_FRONTEND_IP:-172.29.0.10}" in compose
    assert "subnet: ${TOWNLIGHT_RECORDS_DOCKER_SUBNET:-172.29.0.0/24}" in compose
    assert "ip_range: ${TOWNLIGHT_RECORDS_DOCKER_IP_RANGE:-172.29.0.128/25}" in compose
    assert "172.28.0.0/24" not in compose

    backend = (ROOT / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "--proxy-headers" in backend
    assert "--forwarded-allow-ips=${TOWNLIGHT_RECORDS_FRONTEND_IP:-172.29.0.10}" in backend
    assert '"sh", "-c"' in backend

    dev_compose = (ROOT / "docker-compose.dev.yml").read_text(encoding="utf-8")
    assert "--proxy-headers" in dev_compose
    assert "--forwarded-allow-ips=${TOWNLIGHT_RECORDS_FRONTEND_IP:-172.29.0.10}" in dev_compose

    frontend = (ROOT / "Dockerfile.frontend").read_text(encoding="utf-8")
    assert "location /api/v1/" in frontend
    api_v1_block = frontend.split("location /api/v1/ {", 1)[1].split("}", 1)[0]
    assert "proxy_pass http://api:8000;" in api_v1_block
    assert "location = /robots.txt" in frontend
    assert "location = /llms.txt" in frontend
    assert "location = /health" in frontend
    assert "X-Forwarded-For" in frontend

    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for env_name in (
        "TOWNLIGHT_RECORDS_PUBLIC_AGENTS_ENABLED=true",
        "TOWNLIGHT_RECORDS_AI_TRAINING_ALLOWED=false",
        "TOWNLIGHT_RECORDS_DELEGATED_AGENTS_ENABLED=false",
        "TOWNLIGHT_RECORDS_AGENT_RATE_LIMIT_PER_MINUTE=60",
        "TOWNLIGHT_RECORDS_DOCKER_SUBNET=172.29.0.0/24",
        "TOWNLIGHT_RECORDS_DOCKER_IP_RANGE=172.29.0.128/25",
        "TOWNLIGHT_RECORDS_FRONTEND_IP=172.29.0.10",
    ):
        assert env_name in env_example

class _UvicornRootPath:
    """Simulate uvicorn setting scope['path'] = root_path + request path."""

    def __init__(self, target_app, root_path: str) -> None:
        self.app = target_app
        self.root_path = root_path

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            scope = dict(scope)
            scope["root_path"] = self.root_path
            scope["path"] = self.root_path + scope["path"]
        await self.app(scope, receive, send)


def _async_client(target_app, ip: str, *, root_path: str = ""):
    transport = ASGITransport(app=target_app, client=(ip, 50000), root_path=root_path)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.asyncio
async def test_trailing_newline_path_cannot_bypass_public_policy_or_rate_limit(
    agent_app,
    agent_client,
):
    app, _ = agent_app
    client, _ = agent_client
    off = await client.put("/api/v1/agent/policy", json={"public_agents_enabled": False})
    assert off.status_code == 200

    for path in (
        "/api/v1/public/portal-mode%0A",
        "/llms.txt%0A",
        "/api/v1/public/openapi.json%0A",
        "/health%0A",
        "/robots.txt%0A",
    ):
        response = await client.get(path)
        assert response.status_code == 403, path
        assert response.json()["error"]["code"] == "public_agents_disabled"
    assert (await client.get("/health")).status_code == 200

    enabled = await client.put(
        "/api/v1/agent/policy",
        json={"public_agents_enabled": True, "rate_limit_per_minute": 1},
    )
    assert enabled.status_code == 200

    async with _async_client(app, "198.51.100.42") as limited:
        first = await limited.get("/api/v1/public/portal-mode%0A")
        assert first.status_code in {200, 404}, first.text
        second = await limited.get("/api/v1/public/portal-mode%0A")
        assert second.status_code == 429, second.text
        assert second.json()["error"]["code"] == "public_rate_limited"

    async with _async_client(app, "198.51.100.43") as other:
        first_page = await other.get("/api/v1/public/portal-mode%0A")
        assert first_page.status_code in {200, 404}, first_page.text
        second_page = await other.get("/api/v1/public/portal-mode%0A")
        assert second_page.status_code == 429, second_page.text
        assert second_page.json()["error"]["code"] == "public_rate_limited"


@pytest.mark.asyncio
async def test_trailing_slash_root_path_enforces_public_policy_rate_limit_and_mcp(
    agent_app,
    agent_client,
):
    app, _ = agent_app
    client, _ = agent_client
    created = await client.post(
        "/api/v1/agent/tokens",
        json={"name": "trailing-slash-root-agent", "scopes": ["read"]},
    )
    assert created.status_code == 201, created.text
    token = created.json()["bearer_token"]
    off = await client.put(
        "/api/v1/agent/policy",
        json={"delegated_agents_enabled": True, "public_agents_enabled": False},
    )
    assert off.status_code == 200

    wrapped = _UvicornRootPath(app, "/records/")
    async with _async_client(wrapped, "198.51.100.44") as prefixed:
        for path in (
            "/api/v1/public/portal-mode",
            "/llms.txt",
            "/api/v1/public/openapi.json",
        ):
            response = await prefixed.get(path)
            assert response.status_code == 403, (path, response.text)
            assert response.json()["error"]["code"] == "public_agents_disabled"
        mcp = await prefixed.post(
            "/api/v1/agent/mcp",
            headers={"Authorization": f"Bearer {token}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert mcp.status_code == 200, mcp.text
        assert {tool["name"] for tool in mcp.json()["result"]["tools"]} == {
            "records_health",
            "records_portal_mode",
        }

    enabled = await client.put(
        "/api/v1/agent/policy",
        json={"public_agents_enabled": True, "rate_limit_per_minute": 1},
    )
    assert enabled.status_code == 200
    async with _async_client(wrapped, "198.51.100.45") as limited:
        first = await limited.get("/api/v1/public/portal-mode")
        assert first.status_code in {200, 404}, first.text
        second = await limited.get("/api/v1/public/portal-mode")
        assert second.status_code == 429, second.text
        assert second.json()["error"]["code"] == "public_rate_limited"


@pytest.mark.asyncio
async def test_odd_root_path_values_enforce_public_policy_and_rate_limit(
    agent_app,
    agent_client,
):
    app, _ = agent_app
    client, _ = agent_client
    off = await client.put("/api/v1/agent/policy", json={"public_agents_enabled": False})
    assert off.status_code == 200

    for index, root_path in enumerate(("records", "records/", "//records")):
        wrapped = _UvicornRootPath(app, root_path)
        async with _async_client(wrapped, f"198.51.100.{60 + index}") as prefixed:
            for path in (
                "/api/v1/public/portal-mode",
                "/llms.txt",
                "/api/v1/public/openapi.json",
            ):
                response = await prefixed.get(path)
                assert response.status_code == 403, (root_path, path, response.text)
                assert response.json()["error"]["code"] == "public_agents_disabled"

    enabled = await client.put(
        "/api/v1/agent/policy",
        json={"public_agents_enabled": True, "rate_limit_per_minute": 1},
    )
    assert enabled.status_code == 200
    for index, root_path in enumerate(("records", "records/", "//records")):
        wrapped = _UvicornRootPath(app, root_path)
        async with _async_client(wrapped, f"198.51.100.{70 + index}") as prefixed:
            first = await prefixed.get("/api/v1/public/portal-mode")
            assert first.status_code in {200, 404}, (root_path, first.text)
            second = await prefixed.get("/api/v1/public/portal-mode")
            assert second.status_code == 429, (root_path, second.text)
            assert second.json()["error"]["code"] == "public_rate_limited"
