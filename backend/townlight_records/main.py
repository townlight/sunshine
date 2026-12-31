from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from townlight_records.agent_ready import mount_records_agent_ready
from townlight_records.audit import AuditMiddleware, audit_router
from townlight_records.auth import auth_router, register_router, users_router
from townlight_records.config import APP_VERSION, settings
from townlight_records.database import engine
from townlight_records.models.user import User, UserRole
from townlight_records.requests.reuse import RefusedDocument
from townlight_records.schemas.user import AdminUserCreate


class PortalModeResponse(BaseModel):
    """T5D — schema for ``GET /config/portal-mode``.

    Exposed to the frontend on boot so it can branch routing without a
    user-identity lookup. The payload is intentionally the single field
    below — no staff config, no user state, no schema version.
    """

    mode: Literal["public", "private"] = Field(
        description=(
            "Active portal posture for this deployment. "
            "``public`` = minimal resident surface (landing + "
            "authenticated records-request submission + resident "
            "registration) reachable without staff auth. "
            "``private`` = staff-only; no public routes, no resident "
            "self-registration."
        ),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Auto-run Alembic migrations on startup
    # NOTE: In multi-instance deployments, Alembic uses advisory locks to prevent
    # concurrent migration runs. This is safe for single-instance Docker Compose
    # but should be documented for Kubernetes deployments.
    import subprocess
    result = subprocess.run(  # noqa: ASYNC221
        ["alembic", "upgrade", "head"],
        capture_output=True, text=True, cwd="/app",
    check=False, )
    if result.returncode == 0:
        print("Migrations: up to date")
    else:
        print(f"Migration warning: {result.stderr.strip()}")

    # Create first admin user on startup if it doesn't exist
    from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
    from sqlalchemy import select

    from townlight_records.auth.manager import UserManager
    from townlight_records.database import async_session_maker

    async with async_session_maker() as session:
        result = await session.execute(select(User).limit(1))
        if result.scalar_one_or_none() is None:
            user_db = SQLAlchemyUserDatabase(session, User)
            manager = UserManager(session=session, user_db=user_db)
            user_create = AdminUserCreate(
                email=settings.first_admin_email,
                password=settings.first_admin_password,
                full_name="System Administrator",
                role=UserRole.ADMIN,
                is_superuser=True,
                is_active=True,
                is_verified=True,
            )
            from sqlalchemy.exc import IntegrityError
            try:
                user = await manager.create(user_create)
                user.must_change_password = True
                await session.commit()
            except IntegrityError:
                await session.rollback()  # Already created by another instance

    # Auto-load systems catalog on startup
    from townlight_records.catalog.loader import load_catalog

    async with async_session_maker() as session:
        count = await load_catalog(session)
        if count > 0:
            print(f"Loaded {count} systems catalog entries")

    # T5B: first-boot baseline seeding. Skip-if-exists on every row, so
    # re-runs of the lifespan are idempotent and never duplicate or revert
    # operator customizations. Needs the first admin user for
    # created_by / updated_by attribution — runs AFTER the admin-creation
    # block above. See app/seed/first_boot.py for upsert policy details.
    from townlight_records.seed import run_first_boot_seeds

    async with async_session_maker() as session:
        result = await session.execute(
            select(User).where(User.role == UserRole.ADMIN).limit(1)
        )
        admin = result.scalar_one_or_none()
        if admin is None:
            # Defensive — the admin-creation block above should have
            # guaranteed at least one admin exists. Log and continue;
            # seeding is deferred to the next startup.
            print(
                "T5B seed: skipped — no admin user found. "
                "First-boot seeding will retry on the next lifespan start."
            )
        else:
            await run_first_boot_seeds(session, admin.id)

    # P2-S5D: sign audit checkpoints on a fixed cadence while the app runs.
    from townlight_records.audit.checkpoint_schedule import (
        start_checkpoint_schedule,
        stop_checkpoint_schedule,
    )
    from townlight_records.request_pile.ai.runner import start_pile_ai, stop_pile_ai
    from townlight_records.request_pile.mail_sign_in import stop_mail_sign_in

    checkpoint_task = await start_checkpoint_schedule()
    pile_ai_task = await start_pile_ai()
    try:
        yield
    finally:
        await stop_mail_sign_in()
        await stop_pile_ai(pile_ai_task)
        await stop_checkpoint_schedule(checkpoint_task)
        await engine.dispose()


def create_app(
    *, desktop_profile_root: Path | None = None,
    desktop_enabled_modules: frozenset[str] = frozenset(),
    desktop_domain_enabled: bool = False,
) -> FastAPI:
    app = FastAPI(
        title='Townlight Records',
        description='AI-powered open records support for American cities',
        version=APP_VERSION,
        lifespan=lifespan,
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # The normal FastAPI 422 answer repeats the request body, which can hold
        # the mailbox password. The request pile answers with one plain sentence.
        # So do the routes for the private page of a request.
        path = request.url.path
        if (path.startswith("/desktop/v1/request-pile")
                or path.startswith("/desktop/v1/requests/") and "/website/" in path):
            return JSONResponse(
                status_code=422,
                content={"detail": "The information sent was not valid. Check each field and try again."},
            )
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(RefusedDocument)
    async def refused_document(_request: Request, exc: RefusedDocument):
        return JSONResponse(status_code=exc.status_code,
                            content={"detail": exc.detail, "document": exc.document})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_middleware(AuditMiddleware)

    # Rate limiting on login: 5 requests/minute per IP.
    # Uses in-memory tracking via middleware since fastapi-users generates the
    # login route and slowapi decorators can't be applied directly.
    import time
    from collections import OrderedDict
    _MAX_TRACKED_IPS = 10_000
    _login_attempts: OrderedDict[str, list[float]] = OrderedDict()

    @app.middleware("http")
    async def rate_limit_login(request: Request, call_next):
        if request.url.path == "/auth/jwt/login" and request.method == "POST":
            client_ip = request.client.host if request.client else "unknown"
            now = time.time()
            window = 60  # seconds
            max_requests = 5
            # Prune old entries for this IP
            if client_ip in _login_attempts:
                _login_attempts[client_ip] = [
                    t for t in _login_attempts[client_ip] if now - t < window
                ]
                if not _login_attempts[client_ip]:
                    del _login_attempts[client_ip]
            if client_ip in _login_attempts and len(_login_attempts[client_ip]) >= max_requests:
                return Response(
                    content="Rate limit exceeded. Try again later.",
                    status_code=429,
                    media_type="text/plain",
                )
            _login_attempts.setdefault(client_ip, []).append(now)
            # Evict oldest IPs if tracking too many
            while len(_login_attempts) > _MAX_TRACKED_IPS:
                _login_attempts.popitem(last=False)
        return await call_next(request)

    app.include_router(auth_router, prefix="/auth/jwt", tags=["auth"])
    app.include_router(users_router, prefix="/users", tags=["users"])

    # T5D — mount /auth/register only in PORTAL_MODE=public. The gate lives
    # here (at create_app() time) rather than at module-import time so that
    # tests can flip ``settings.portal_mode`` before the ``client`` fixture
    # calls ``create_app`` and get the correct mount behavior for that test.
    # In private mode this branch is skipped, so FastAPI returns 404 for
    # POST /auth/register — the endpoint effectively does not exist on the
    # public wire. Resident self-registration creates UserRole.PUBLIC users
    # (see ``UserCreate.force_public_role`` in ``app.schemas.user``).
    if settings.portal_mode == "public":
        app.include_router(register_router, prefix="/auth", tags=["auth"])

    # T5D — public surface (PORTAL_MODE=public only). Mounted under /public.
    # Provides the authenticated records-request submission endpoint and
    # associated read endpoints for signed-in UserRole.PUBLIC users. In
    # private mode the public router is not mounted, so every /public/*
    # path returns 404. Import is local so the app never imports the
    # module in private mode.
    if settings.portal_mode == "public":
        from townlight_records.public.router import router as public_router
        app.include_router(public_router, prefix="/public", tags=["public"])

    # T5D — unauthenticated portal-mode discovery endpoint. Always
    # mounted, regardless of PORTAL_MODE — the frontend calls this on
    # boot to decide whether to expose the /public/* route tree. The
    # response is intentionally minimal (one string field); it does not
    # leak staff-only configuration or user state. The explicit
    # response_model gives OpenAPI a typed schema (not ``{}``), which
    # means the generated TypeScript client surfaces the exact literal
    # union instead of ``unknown``.
    @app.get(
        "/config/portal-mode",
        tags=["public"],
        response_model=PortalModeResponse,
        summary="Get the deployment's current portal posture.",
    )
    async def get_portal_mode() -> PortalModeResponse:
        return PortalModeResponse(mode=settings.portal_mode)

    @app.get(
        "/api/v1/public/portal-mode",
        tags=["public"],
        response_model=PortalModeResponse,
        summary="Get the deployment's current portal posture for public AI clients.",
    )
    async def get_public_portal_mode() -> PortalModeResponse:
        return PortalModeResponse(mode=settings.portal_mode)

    app.include_router(audit_router)

    from townlight_records.service_accounts import service_accounts_router
    app.include_router(service_accounts_router)

    from townlight_records.admin import admin_router
    app.include_router(admin_router)

    from townlight_records.datasources import datasources_router
    from townlight_records.datasources.sync_failures_router import router as sync_failures_router
    from townlight_records.documents import documents_router
    app.include_router(datasources_router)
    app.include_router(documents_router)
    app.include_router(sync_failures_router)

    from townlight_records.search.router import router as search_router
    app.include_router(search_router)

    from townlight_records.requests import requests_router
    app.include_router(requests_router)

    from townlight_records.exemptions.router import router as exemptions_router
    app.include_router(exemptions_router)

    from townlight_records.analytics.router import router as analytics_router
    app.include_router(analytics_router)

    from townlight_records.city_profile.router import router as city_profile_router
    app.include_router(city_profile_router)

    from townlight_records.onboarding import onboarding_router
    app.include_router(onboarding_router)

    from townlight_records.catalog.router import router as catalog_router
    app.include_router(catalog_router)

    from townlight_records.notifications.router import router as notifications_router
    app.include_router(notifications_router)

    from townlight_records.departments.router import router as departments_router
    app.include_router(departments_router)

    # Native routes are mounted only by the supervised desktop host, never
    # implicitly on the ordinary web application. Modules come from its
    # verified profile, not a request body or an all-modules default.
    if desktop_profile_root is not None:
        from townlight_records.desktop_bridge.router import router as native_router
        app.state.desktop_profile_root = desktop_profile_root
        app.state.desktop_enabled_modules = desktop_enabled_modules
        app.state.desktop_domain_enabled = desktop_domain_enabled
        app.include_router(native_router)

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": APP_VERSION}

    mount_records_agent_ready(app, desktop_profile_root=desktop_profile_root)

    return app


app = create_app()
