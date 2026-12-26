"""Native routes for the private page of one request, base /desktop/v1/requests/{id}/website."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.database import get_async_session
from townlight_records.desktop_bridge.request_pile_router import _commit_call, pile_user
from townlight_records.models.user import User
from townlight_records.request_pile.queries import request_detail
from townlight_records.request_pile.schemas import NewLinkIn, PutOnPageIn, TakeBackIn
from townlight_records.requests import private_page

router = APIRouter(prefix="/requests/{request_id}/website", tags=["request-website"])


async def _then_detail(session, request_id, awaitable):
    async def run():
        await awaitable
        return await request_detail(session, request_id)
    return await _commit_call(session, run())


@router.post("/release")
async def post_release(
    request: Request,
    request_id: uuid.UUID,
    data: PutOnPageIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _then_detail(session, request_id, private_page.put_on_page(
        session, request_id, data, actor=actor, native_role=request.state.native_role,
        profile_root=request.app.state.desktop_profile_root))


@router.post("/releases/{release_id}/withdraw")
async def post_withdraw(
    request: Request,
    request_id: uuid.UUID,
    release_id: uuid.UUID,
    data: TakeBackIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _then_detail(session, request_id, private_page.take_back(
        session, request_id, release_id, data, actor=actor,
        native_role=request.state.native_role))


@router.post("/new-link")
async def post_new_link(
    request: Request,
    response: Response,
    request_id: uuid.UUID,
    data: NewLinkIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    # The only answer with a token. No program may keep it.
    response.headers["Cache-Control"] = "no-store"
    return await _commit_call(session, private_page.new_link(
        session, request_id, data, actor=actor, native_role=request.state.native_role))
