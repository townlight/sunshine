import asyncio
import os
import re
import sys
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Set a proper-length JWT secret before importing settings to suppress warnings
os.environ.setdefault("JWT_SECRET", "a" * 64)
os.environ["TESTING"] = "1"

# T6 / ENG-001 — provide a valid Fernet key for at-rest encryption tests.
# Generated once per pytest process. The testing=True short-circuit in
# Settings.check_encryption_key means this env var isn't strictly required
# to pass startup validation, but `townlight_records.security.at_rest._get_fernet()`
# will still try to build a real Fernet instance on first encrypt/decrypt,
# and that call fails with a cryptic binascii error if the key is empty
# or malformed. Setting a real Fernet-generated key here makes every test
# that touches EncryptedJSONB work out of the box.
if not os.environ.get("ENCRYPTION_KEY"):
    from cryptography.fernet import Fernet as _Fernet
    os.environ["ENCRYPTION_KEY"] = _Fernet.generate_key().decode()



import townlight_records.database
from townlight_records.config import settings
from townlight_records.database import get_async_session
from townlight_records.main import create_app
from townlight_records.models.departments import Department
from townlight_records.models.sync_failure import SyncFailure, SyncRunLog  # noqa: F401 — registers with Base.metadata
from townlight_records.models.user import User, UserRole

# Cross-repository desktop tests use the same pinned runtime as the installer.
# CI supplies installed sibling packages; local work uses the adjacent checkout.
_runtime_override = os.environ.get("TOWNLIGHT_TEST_RUNTIME_ROOT")
DESKTOP_RUNTIME_ROOT = Path(_runtime_override) if _runtime_override else next(
    (parent / "townlight/desktop/runtime/python-services"
     for parent in Path(__file__).resolve().parents
     if (parent / "townlight/desktop/runtime/python-services").is_dir()), None)
if DESKTOP_RUNTIME_ROOT is not None:
    if not DESKTOP_RUNTIME_ROOT.is_dir():
        raise RuntimeError("Configured paired Townlight runtime is missing")
    sys.path.insert(0, str(DESKTOP_RUNTIME_ROOT))

# Build test database URL — replace only the database name (last segment)
_base = settings.database_url.rsplit("/", 1)[0]
# Another name lets two test runs use one PostgreSQL at the same time.
TEST_DATABASE = os.environ.get("TOWNLIGHT_RECORDS_TEST_DATABASE", "townlight_records_test")
if not re.fullmatch(r"[a-z0-9_]{1,40}test[a-z0-9_]{0,12}", TEST_DATABASE):
    # The fixture below deletes this database.
    raise RuntimeError("TOWNLIGHT_RECORDS_TEST_DATABASE must be a plain name with the word test.")
TEST_DATABASE_URL = f"{_base}/{TEST_DATABASE}"

# Sync URL for schema setup/teardown (avoids async concurrency issues)
_sync_url = TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg2")

# Per-test async engine and session maker — populated by the client fixture.
# Creating the engine at module level ties it to the import-time event loop
# (which doesn't exist yet), causing "Future attached to a different loop" errors
# when pytest-asyncio creates per-function event loops.  These are set fresh
# for each test inside client() so asyncpg internals are always loop-correct.
_test_engine = None
_test_session_maker = None


class _SessionProxy:
    """Callable that delegates to the per-test session maker set by the client fixture.

    Implemented as a class instance rather than a function so that pytest does not
    collect it as a test when test files do 'from tests.conftest import test_session_maker'.
    """
    def __call__(self):
        return _test_session_maker()


# Imported by test_deadline_notifications, test_smtp_delivery, test_audit, etc.
test_session_maker = _SessionProxy()


@pytest.fixture
def department_read_grant(client, monkeypatch):
    """Explicit synthetic persisted authority for tests that exercise request reads."""
    from townlight_core.auth.department_scope import record_department_grant

    scope_id = "records-test"
    monkeypatch.setattr(settings, "authority_scope_id", scope_id)

    async def grant(token: str, department_id: uuid.UUID) -> None:
        response = await client.get(
            "/users/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        user = response.json()
        async with test_session_maker() as session:
            await record_department_grant(
                session,
                scope_id=scope_id,
                subject=user["email"],
                department_id=department_id,
                roles=[user["role"]],
                recorded_by="synthetic-test-administrator",
            )
            await session.commit()

    return grant


def get_test_session():
    """Alias for test_session_maker — usable without the conftest collection concern."""
    return _test_session_maker()


def _recreate(name: str, template: str = "") -> None:
    """Drop one test database and make it again, empty or as a copy of another one."""
    # Use the maintenance database even when CI config points at the test database.
    # A connection cannot drop its own database.
    maintenance_url = sa.engine.make_url(_sync_url).set(database="postgres")
    main_engine = create_engine(maintenance_url, echo=False)
    with main_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        # WITH (FORCE) atomically terminates all connections before dropping —
        # avoids the race condition between pg_terminate_backend and DROP DATABASE
        # (requires PostgreSQL 13+; the project targets PostgreSQL 17).
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(sa.text(
            f'CREATE DATABASE "{name}"' + (f' TEMPLATE "{template}"' if template else "")))
    main_engine.dispose()


@pytest.fixture(scope="session")
def migrated_db():
    """Run all migrations once, in a database that every test copies. Gives its name.

    Each test ran them before, about five seconds each. A new database has a clean vector
    extension. DROP SCHEMA CASCADE orphans the pg_extension namespace OID, making subsequent
    CREATE EXTENSION a no-op while the actual type is gone.
    Uses a subprocess for alembic so asyncio.run() gets a fresh event loop and
    DATABASE_URL resolves to the test DB without touching the live DB.
    """
    import subprocess
    import sys
    from pathlib import Path

    backend_dir = str(Path(__file__).parent.parent)
    name = f"{TEST_DATABASE}_migrated"
    url = f"{_base}/{name}"
    _recreate(name)
    sync_engine = create_engine(url.replace("postgresql+asyncpg", "postgresql+psycopg2"), echo=False)
    with sync_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))

    # Run all migrations in a subprocess (avoids asyncio.run() conflicting with
    # pytest-asyncio's event loop; DATABASE_URL points at the test DB).
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    check=False, )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed:\n{result.stderr}\n{result.stdout}"
        )

    # Seed one admin user so tests using (SELECT id FROM users LIMIT 1) get a valid FK.
    with sync_engine.connect() as conn:
        conn.execute(sa.text("""
            INSERT INTO users (id, email, hashed_password, is_active, is_superuser, is_verified, role, full_name)
            VALUES (
                gen_random_uuid(),
                'seed-admin@test.internal',
                'x',
                true, true, true, 'admin', 'Seed Admin'
            )
            ON CONFLICT DO NOTHING
        """))
        conn.commit()
    # PostgreSQL cannot copy a database that has an open connection.
    sync_engine.dispose()
    return name


@pytest.fixture
def setup_db(migrated_db):
    """A new test database with all migrations, the vector extension and one admin."""
    _recreate(TEST_DATABASE, migrated_db)


async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
    async with _test_session_maker() as session:
        yield session


@pytest.fixture
async def client(setup_db) -> AsyncGenerator[AsyncClient, None]:
    global _test_engine, _test_session_maker
    # Create a fresh engine per test so asyncpg internals are tied to this
    # test's event loop — prevents "Future attached to a different loop" errors.
    _test_engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
    _test_session_maker = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

    original_session_maker = townlight_records.database.async_session_maker
    townlight_records.database.async_session_maker = _test_session_maker

    _app = create_app()
    _app.dependency_overrides[get_async_session] = override_get_session
    async with AsyncClient(
        transport=ASGITransport(app=_app), base_url="http://test"
    ) as ac:
        yield ac

    townlight_records.database.async_session_maker = original_session_maker
    await _test_engine.dispose()
    # Flush asyncpg's pending cancel/close callbacks so PostgreSQL can immediately
    # reclaim the connection slots.  Without this, GC-triggered Connection._cancel()
    # coroutines run after the event loop closes, leaving connections open in
    # PostgreSQL until TCP timeout — causing "too many clients" after many tests.
    await asyncio.sleep(0.05)
    import gc
    gc.collect()  # force-collect any unreferenced asyncpg Connection objects now
    await asyncio.sleep(0)  # second pass to process newly scheduled cancel callbacks
    _test_engine = None
    _test_session_maker = None


async def _create_test_user(email: str, password: str, full_name: str, role: UserRole) -> None:
    """Create a user directly via UserManager (no HTTP endpoint needed)."""
    from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase

    from townlight_records.auth.manager import UserManager
    from townlight_records.schemas.user import AdminUserCreate

    async with _test_session_maker() as session:
        user_db = SQLAlchemyUserDatabase(session, User)
        manager = UserManager(session=session, user_db=user_db)
        user_create = AdminUserCreate(
            email=email,
            password=password,
            full_name=full_name,
            role=role,
            is_active=True,
            is_verified=True,
            is_superuser=(role == UserRole.ADMIN),
        )
        await manager.create(user_create)


async def build_data_source(session, **kwargs):
    """T6 / ENG-001 — thin ORM-based helper for creating a DataSource in tests.

    Replaces raw ``INSERT INTO data_sources ...`` SQL across the test
    suite so writes go through the ``EncryptedJSONB`` TypeDecorator and
    ``connection_config`` is encrypted at rest.

    Deliberately minimal: no factory framework, no default-value magic.
    Callers pass the exact field values they want; SQLAlchemy column
    defaults (``id=uuid.uuid4()``, ``is_active=True``, ``created_at=now()``,
    etc.) fill the rest. Works with any AsyncSession the caller provides.
    """
    from townlight_records.models.document import DataSource

    ds = DataSource(**kwargs)
    session.add(ds)
    await session.flush()
    return ds


@pytest.fixture
async def admin_token(client: AsyncClient) -> str:
    """Create an admin user directly and return JWT token."""
    email = f"admin-{uuid.uuid4().hex[:8]}@test.com"
    password = "adminpass123"
    await _create_test_user(email, password, "Test Admin", UserRole.ADMIN)
    login = await client.post(
        "/auth/jwt/login",
        data={"username": email, "password": password},
    )
    return login.json()["access_token"]


@pytest.fixture
async def staff_token(client: AsyncClient) -> str:
    """Create a staff user directly and return JWT token."""
    email = f"staff-{uuid.uuid4().hex[:8]}@test.com"
    password = "staffpass123"
    await _create_test_user(email, password, "Test Staff", UserRole.STAFF)
    login = await client.post(
        "/auth/jwt/login",
        data={"username": email, "password": password},
    )
    return login.json()["access_token"]


# ---------------------------------------------------------------------------
# Department-aware helpers and fixtures (Phase 2)
# ---------------------------------------------------------------------------

async def _create_department(name: str, code: str) -> uuid.UUID:
    """Create a department directly in test DB, return its ID."""
    async with _test_session_maker() as session:
        dept = Department(name=name, code=code)
        session.add(dept)
        await session.commit()
        await session.refresh(dept)
        return dept.id


async def _create_test_user_in_dept(
    email: str, password: str, full_name: str, role: UserRole, department_id: uuid.UUID
) -> None:
    """Create a user with a department assignment."""
    from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase

    from townlight_records.auth.manager import UserManager
    from townlight_records.schemas.user import AdminUserCreate

    async with _test_session_maker() as session:
        user_db = SQLAlchemyUserDatabase(session, User)
        manager = UserManager(session=session, user_db=user_db)
        user_create = AdminUserCreate(
            email=email,
            password=password,
            full_name=full_name,
            role=role,
            department_id=department_id,
            is_active=True,
            is_verified=True,
            is_superuser=False,
        )
        await manager.create(user_create)


@pytest.fixture
async def dept_a(client: AsyncClient) -> uuid.UUID:
    """Create department A for testing."""
    return await _create_department("Police Department", "PD")


@pytest.fixture
async def dept_b(client: AsyncClient) -> uuid.UUID:
    """Create department B for testing."""
    return await _create_department("Finance Department", "FIN")


@pytest.fixture
async def staff_token_dept_a(client: AsyncClient, dept_a: uuid.UUID) -> str:
    """Staff user in department A."""
    email = f"staff-a-{uuid.uuid4().hex[:8]}@test.com"
    password = "staffpass123"
    await _create_test_user_in_dept(email, password, "Staff A", UserRole.STAFF, dept_a)
    login = await client.post("/auth/jwt/login", data={"username": email, "password": password})
    return login.json()["access_token"]


@pytest.fixture
async def staff_token_dept_b(client: AsyncClient, dept_b: uuid.UUID) -> str:
    """Staff user in department B."""
    email = f"staff-b-{uuid.uuid4().hex[:8]}@test.com"
    password = "staffpass123"
    await _create_test_user_in_dept(email, password, "Staff B", UserRole.STAFF, dept_b)
    login = await client.post("/auth/jwt/login", data={"username": email, "password": password})
    return login.json()["access_token"]


@pytest.fixture
async def reviewer_token_dept_a(client: AsyncClient, dept_a: uuid.UUID) -> str:
    """Reviewer user in department A."""
    email = f"reviewer-a-{uuid.uuid4().hex[:8]}@test.com"
    password = "reviewerpass123"
    await _create_test_user_in_dept(email, password, "Reviewer A", UserRole.REVIEWER, dept_a)
    login = await client.post("/auth/jwt/login", data={"username": email, "password": password})
    return login.json()["access_token"]


@pytest.fixture
async def liaison_token_dept_a(client: AsyncClient, dept_a: uuid.UUID) -> str:
    """Liaison user in department A."""
    email = f"liaison-a-{uuid.uuid4().hex[:8]}@test.com"
    password = "liaisonpass123"
    await _create_test_user_in_dept(email, password, "Liaison A", UserRole.LIAISON, dept_a)
    login = await client.post("/auth/jwt/login", data={"username": email, "password": password})
    return login.json()["access_token"]


# ---------------------------------------------------------------------------
# Direct DB session fixtures — used by idempotency / integration tests
# ---------------------------------------------------------------------------

@pytest.fixture
async def db_session(setup_db):
    """Direct async session for integration tests that need DB access without HTTP layer."""
    engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    session = session_maker()
    try:
        yield session
    finally:
        # Don't rollback — the database is dropped and recreated per test via setup_db.
        # Attempting rollback in the pytest-asyncio finalizer runs on a NEW event loop,
        # causing "Future attached to a different loop" on the asyncpg connection.
        await engine.dispose()
        import gc
        gc.collect()


@pytest.fixture
async def db_session_factory(setup_db):
    """Returns a per-test session_maker for concurrency tests needing independent sessions.

    Each session created via db_session_factory() is independent — no shared transaction.
    Usage: async with db_session_factory() as s1, db_session_factory() as s2: ...

    The engine is disposed in teardown to prevent asyncpg connection leaks.
    """
    engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield session_maker
    await engine.dispose()
    import gc
    gc.collect()
