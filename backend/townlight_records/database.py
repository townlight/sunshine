from collections.abc import AsyncGenerator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from townlight_records.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    pool_recycle=3600,
)
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def bind_sources(session: AsyncSession, state) -> None:
    """Give a session the live sources of the other modules. Without them no document from Planning,
    Permitting or Inspections counts as public. `state` is the state of the Records app."""
    for origin in ("planning", "permitting", "inspections"):
        session.info[f"{origin}_source_provider"] = getattr(state, f"desktop_{origin}_sources", None)


async def get_async_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        bind_sources(session, request.app.state)
        yield session
