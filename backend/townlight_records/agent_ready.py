"""ForkCommons Agent-Ready Standard v1.0 wiring for Townlight Records."""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.routing import APIRoute, request_response
from townlight_core.agent_ready import (
    AgentAccessStore,
    HumanOnlyAccessError,
    assert_human_only_route,
    load_policy_from_env,
    mount_agent_ready,
)
from townlight_core.agent_ready.openapi import strip_root_prefix

from townlight_records.auth.dependencies import require_role
from townlight_records.config import APP_VERSION, settings
from townlight_records.models.user import User, UserRole

ENV_PREFIX = "TOWNLIGHT_RECORDS"
AGENT_ROUTES_PREFIX = "/api/v1/agent"
DISCOVERY_EXEMPT_PATHS = frozenset(
    {
        "/health",
        "/robots.txt",
        "/llms.txt",
        "/api/v1/public/openapi.json",
        "/api/v1/public/portal-mode",
    }
)


def resolve_agent_access_path(desktop_profile_root: Path | None = None) -> Path:
    """Resolve the persistent AgentAccessStore sidecar path for Records."""
    override = os.environ.get("TOWNLIGHT_RECORDS_AGENT_ACCESS_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    if desktop_profile_root is not None:
        return desktop_profile_root / "agent-access" / "townlight-records.json"
    profile_root = os.environ.get("TOWNLIGHT_PROFILE_ROOT", "").strip()
    if profile_root:
        return Path(profile_root).expanduser() / "agent-access" / "townlight-records.json"
    if settings.testing:
        return Path(tempfile.gettempdir()) / "townlight-agent-access" / (
            f"townlight-records-{os.getpid()}-{uuid.uuid4().hex[:8]}.json"
        )
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app_data) / "CivicSuite" / "agent-access" / "townlight-records.json"
    return Path.home() / ".local" / "state" / "townlight" / "agent-access" / "townlight-records.json"


async def require_agent_operator(
    user: User = Depends(require_role(UserRole.ADMIN)),
) -> str:
    """Operator dependency: authenticated Townlight Records administrator session."""
    return user.email


def _is_human_only_exempt(path: str) -> bool:
    if path in DISCOVERY_EXEMPT_PATHS:
        return True
    return path == AGENT_ROUTES_PREFIX or path.startswith(AGENT_ROUTES_PREFIX + "/")


def _records_health() -> dict[str, Any]:
    return {"status": "ok", "version": APP_VERSION}


def _records_portal_mode() -> dict[str, Any]:
    return {"mode": settings.portal_mode}


def _wrap_llms_route(app: FastAPI) -> None:
    """Disclose that operator controls are API-only until a dedicated UI/CLI ships."""
    for route in app.router.routes:
        if isinstance(route, APIRoute) and route.path == "/llms.txt" and "GET" in route.methods:
            original = route.endpoint

            def _llms_with_status(request: Request, _original: Any = original) -> Any:
                response = _original(request)
                if isinstance(response, PlainTextResponse) and response.status_code == 200:
                    body = (
                        response.body.decode("utf-8")
                        if isinstance(response.body, bytes)
                        else str(response.body)
                    )
                    body = body.replace(
                        "host module supplies operator UI controls",
                        "operator controls are API-only on unreleased master; dedicated UI/CLI pending",
                    )
                    body += (
                        "\n## Operator Control Surface Status\n"
                        "- Agent Access policy, token, and audit controls are API-only on unreleased "
                        "`master`; a dedicated Agent Access UI panel or CLI is pending.\n"
                    )
                    return PlainTextResponse(body)
                return response

            route.endpoint = _llms_with_status
            route.dependant.call = _llms_with_status
            route.app = request_response(route.get_route_handler())
            return


def mount_records_agent_ready(
    app: FastAPI,
    *,
    desktop_profile_root: Path | None = None,
) -> AgentAccessStore:
    """Mount Level 0-3 Agent-Ready discovery, policy, MCP, and audit routes."""
    store = AgentAccessStore(
        resolve_agent_access_path(desktop_profile_root),
        valid_scopes=("read",),
        default_policy=load_policy_from_env(ENV_PREFIX),
    )
    app.state.agent_access_store = store

    @app.middleware("http")
    async def _human_only_gate(request: Request, call_next: Any) -> Any:
        raw_path = request.scope.get("path") or request.url.path
        root_path = request.scope.get("root_path") or ""
        path = strip_root_prefix(raw_path, root_path)
        if not _is_human_only_exempt(path):
            try:
                assert_human_only_route(request)
            except HumanOnlyAccessError as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return await call_next(request)

    mount_agent_ready(
        app,
        product_name="Townlight Records",
        version=APP_VERSION,
        summary="AI-powered open records support for American cities.",
        store=store,
        require_operator=require_agent_operator,
        public_routes=("/health", "/api/v1/public/portal-mode"),
        allow_robot_paths=("/api/v1/public/", "/health", "/llms.txt"),
        disallow_robot_paths=(
            "/api/v1/agent/",
            "/auth/",
            "/users/",
            "/public/",
            "/admin/",
            "/audit/",
            "/datasources/",
            "/documents/",
            "/search/",
            "/requests/",
            "/exemptions/",
            "/analytics/",
            "/city-profile",
            "/onboarding/",
            "/catalog/",
            "/notifications/",
            "/departments/",
            "/service-accounts/",
            "/desktop/",
            "/request-pile/",
            "/config/portal-mode",
            "/openapi.json",
            "/docs",
            "/redoc",
        ),
        mcp_tools={
            "records_health": (
                "read",
                "Return Townlight Records health status and version.",
                _records_health,
            ),
            "records_portal_mode": (
                "read",
                "Return the configured portal posture (public or private).",
                _records_portal_mode,
            ),
        },
        docs_url="https://townlight.github.io/manuals/records.html",
        repository_url="https://github.com/townlight/sunshine",
    )
    _wrap_llms_route(app)
    return store
