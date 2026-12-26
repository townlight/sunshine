"""Native routes for the request pile, base /desktop/v1/request-pile."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from townlight_records.database import get_async_session
from townlight_records.models.user import User
from townlight_records.request_pile import answers, mail_sign_in, released_before, service
from townlight_records.request_pile.importing import TooLargeError, get_import
from townlight_records.request_pile.mailbox import MailboxError
from townlight_records.request_pile.queries import request_detail, request_original
from townlight_records.request_pile.schemas import (
    AddIn,
    AnswerIn,
    AnswerTextIn,
    AttachReleasedIn,
    CopyReuseIn,
    DueDateIn,
    ImportIn,
    LocalAIIn,
    MailboxIn,
    MailSignInIn,
    MailSignInUseIn,
    MarkDecideIn,
    PileAnswerIn,
    PileDecideIn,
    ReceivedDateIn,
    SettingsIn,
    WebsiteIn,
)
from townlight_records.requests import private_page, reuse

router = APIRouter(prefix="/request-pile", tags=["request-pile"])

AnswerKind = Literal["copies", "not_kept", "question", "acknowledgement"]


async def pile_user(
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    proof: str | None = Header(default=None, alias="X-Townlight-Session"),
) -> User:
    from townlight_records.auth.native_identity import mapped_native_actor

    return await mapped_native_actor(request, session, proof, "townlight_records")


async def _commit_call(session: AsyncSession, awaitable):
    try:
        result = await awaitable
        await session.commit()
        return result
    except service.NotFoundError as error:
        await session.rollback()
        raise HTTPException(404, str(error)) from None
    except LookupError as error:
        await session.rollback()
        raise HTTPException(404, str(error)) from None
    except service.NotAllowedError as error:
        await session.rollback()
        raise HTTPException(403, str(error)) from None
    except service.ConflictError as error:
        await session.rollback()
        raise HTTPException(409, str(error)) from None
    except TooLargeError as error:
        await session.rollback()
        raise HTTPException(413, str(error)) from None
    except (ValueError, TypeError) as error:
        await session.rollback()
        raise reuse.http_error(422, error) from None


@router.get("/settings")
async def get_settings(
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    settings = await service.get_settings_row(session)
    result = service.settings_read(settings)
    await session.commit()
    return result


@router.put("/settings")
async def put_settings(
    request: Request,
    data: SettingsIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, service.update_settings(session, data, actor=actor,
                                        native_role=request.state.native_role)
    )


@router.put("/website")
async def put_website(
    request: Request,
    data: WebsiteIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, private_page.save_website(session, data, actor=actor,
                                           native_role=request.state.native_role)
    )


@router.get("/local-ai")
async def get_local_ai(
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    result = await service.ai_status(session, native_role=request.state.native_role)
    await session.commit()
    return result


@router.put("/local-ai")
async def put_local_ai(
    request: Request,
    data: LocalAIIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, service.set_ai(session, data.enabled, actor=actor,
                                native_role=request.state.native_role)
    )


@router.put("/mailbox")
async def put_mailbox(
    request: Request,
    data: MailboxIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, service.save_mailbox(session, data, actor=actor, native_role=request.state.native_role)
    )


@router.delete("/mailbox")
async def delete_mailbox(
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, mail_sign_in.forget(session, mail_sign_in.desk.web, actor=actor,
                                     native_role=request.state.native_role)
    )


@router.post("/mailbox/sign-in")
async def post_mail_sign_in(
    request: Request,
    data: MailSignInIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, mail_sign_in.desk.start(session, data, actor=actor,
                                         native_role=request.state.native_role)
    )


@router.get("/mailbox/sign-in/{sign_in_id}")
async def get_mail_sign_in(sign_in_id: uuid.UUID, actor: User = Depends(pile_user)):
    try:
        return mail_sign_in.desk.find(sign_in_id, actor).view()
    except service.NotFoundError as error:
        raise HTTPException(404, str(error)) from None


@router.post("/mailbox/sign-in/{sign_in_id}/use")
async def post_mail_sign_in_use(
    request: Request,
    sign_in_id: uuid.UUID,
    data: MailSignInUseIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, mail_sign_in.desk.use(session, sign_in_id, data.version, actor=actor,
                                       native_role=request.state.native_role)
    )


@router.delete("/mailbox/sign-in/{sign_in_id}")
async def delete_mail_sign_in(
    sign_in_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(session, mail_sign_in.desk.cancel(session, sign_in_id, actor=actor))


@router.post("/imports")
async def post_import(
    request: Request,
    data: ImportIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.create_import(
            session, files=data.files, mapping=data.mapping, actor=actor,
            native_role=request.state.native_role,
        ),
    )


@router.post("/imports/mailbox")
async def post_mailbox_import(
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    try:
        result = await service.read_mailbox(
            session, actor=actor, native_role=request.state.native_role
        )
        await session.commit()
        return result
    except MailboxError as error:
        await session.commit()
        raise HTTPException(422, str(error)) from None
    except service.NotFoundError as error:
        await session.rollback()
        raise HTTPException(404, str(error)) from None
    except service.ConflictError as error:
        await session.rollback()
        raise HTTPException(409, str(error)) from None
    except TooLargeError as error:
        await session.rollback()
        raise HTTPException(413, str(error)) from None
    except (ValueError, TypeError) as error:
        await session.rollback()
        raise reuse.http_error(422, error) from None


@router.get("/imports/{import_id}")
async def get_import_route(
    import_id: uuid.UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    try:
        result = await get_import(session, import_id, offset=offset, limit=limit)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    await session.commit()
    return result


@router.post("/imports/{import_id}/add")
async def post_import_add(
    request: Request,
    import_id: uuid.UUID,
    data: AddIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.add_import_with_suggestions(
            session, import_id, actor=actor, native_role=request.state.native_role,
            leave_out=data.leave_out,
        ),
    )


@router.post("/imports/{import_id}/discard")
async def post_import_discard(
    request: Request,
    import_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.discard_import(session, import_id, actor=actor, native_role=request.state.native_role),
    )


@router.get("/requests")
async def get_requests(
    view: str = Query("due"),
    search: str | None = Query(default=None, max_length=500),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    try:
        result = await service.list_request_items(
            session, view=view, search=search, offset=offset, limit=limit
        )
    except (ValueError, TypeError) as error:
        raise HTTPException(422, str(error)) from None
    await session.commit()
    return result


@router.get("/requests/{request_id}")
async def get_request(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    try:
        result = await request_detail(session, request_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    await session.commit()
    return result


@router.get("/requests/{request_id}/original")
async def get_request_original(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    try:
        result = await request_original(session, request_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    await session.commit()
    return result


@router.post("/requests/{request_id}/due-date")
async def post_due_date(
    request: Request,
    request_id: uuid.UUID,
    data: DueDateIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.set_due_date(
            session, request_id, data.due_on, data.version, actor=actor,
            native_role=request.state.native_role,
        ),
    )


@router.post("/requests/{request_id}/received-date")
async def post_received_date(
    request: Request,
    request_id: uuid.UUID,
    data: ReceivedDateIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.set_received_date(
            session, request_id, data.received_on, data.version, actor=actor,
            native_role=request.state.native_role,
        ),
    )


@router.get("/piles/{pile_id}")
async def get_pile_route(
    pile_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    try:
        result = await service.get_pile(session, pile_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    await session.commit()
    return result


@router.post("/piles/{pile_id}/decide")
async def post_pile_decide(
    request: Request,
    pile_id: uuid.UUID,
    data: PileDecideIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.decide_pile(
            session, pile_id, data.decision, data.remove, data.version,
            actor=actor, native_role=request.state.native_role,
        ),
    )


@router.post("/marks/{mark_id}/decide")
async def post_mark_decide(
    request: Request,
    mark_id: uuid.UUID,
    data: MarkDecideIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session,
        service.decide_mark(
            session, mark_id, data.decision, actor=actor, native_role=request.state.native_role
        ),
    )


@router.get("/answer-texts")
async def get_answer_texts(
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(session, answers.answer_texts(session))


@router.put("/answer-texts/{kind}")
async def put_answer_text(
    request: Request,
    kind: AnswerKind,
    data: AnswerTextIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, answers.save_answer_text(session, kind, data, actor=actor,
                                          native_role=request.state.native_role)
    )


@router.get("/requests/{request_id}/answer")
async def get_answer(
    request: Request,
    request_id: uuid.UUID,
    kind: AnswerKind | None = Query(None),
    pile_id: uuid.UUID | None = Query(None),
    standard: bool = Query(False),
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, answers.read_answer(session, request_id, kind=kind, pile_id=pile_id,
                                     standard=standard,
                                     profile_root=request.app.state.desktop_profile_root)
    )


@router.post("/requests/{request_id}/answer")
async def post_answer(
    request: Request,
    request_id: uuid.UUID,
    data: AnswerIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    """One person, one press, one request. There is no route for more than one."""
    return await _commit_call(
        session, answers.save_answer(session, request_id, data, actor=actor,
                                     native_role=request.state.native_role,
                                     profile_root=request.app.state.desktop_profile_root)
    )


@router.put("/piles/{pile_id}/answer")
async def put_pile_answer(
    request: Request,
    pile_id: uuid.UUID,
    data: PileAnswerIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, answers.save_pile_answer(session, pile_id, data, actor=actor,
                                          native_role=request.state.native_role)
    )


@router.get("/piles/{pile_id}/answers")
async def get_pile_answers(
    pile_id: uuid.UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(answers.MAX_MEMBERS, ge=1, le=answers.MAX_MEMBERS),
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(
        session, answers.pile_answers(session, pile_id, offset=offset, limit=limit)
    )


@router.get("/requests/{request_id}/copies")
async def get_released_copies(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    return await _commit_call(session, released_before.own_copies(session, request_id))


@router.put("/requests/{request_id}/copies/{copy_id}/reuse")
async def put_copy_reuse(
    request: Request,
    request_id: uuid.UUID,
    copy_id: uuid.UUID,
    data: CopyReuseIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    """One person says who may have one copy. There is no route for more than one."""
    return await _commit_call(
        session, released_before.set_reuse(session, request_id, copy_id, data, actor=actor,
                                           native_role=request.state.native_role)
    )


@router.get("/requests/{request_id}/released-before")
async def get_released_before(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    """Its own call, so the request opens at once."""
    return await _commit_call(session, released_before.released_before(session, request_id))


@router.post("/requests/{request_id}/released-before/{copy_id}")
async def post_released_before(
    request: Request,
    request_id: uuid.UUID,
    copy_id: uuid.UUID,
    data: AttachReleasedIn,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    """One press for one copy. It attaches the copy and releases nothing."""
    return await _commit_call(
        session, released_before.attach_released(
            session, request_id, copy_id, data, actor=actor,
            native_role=request.state.native_role,
            profile_root=request.app.state.desktop_profile_root)
    )


@router.get("/copies/{copy_id}/file")
async def get_copy_file(
    request: Request,
    copy_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    actor: User = Depends(pile_user),
):
    """The bytes of a released copy that anyone may have, for the city computer."""
    stream, copy = await _commit_call(
        session, released_before.open_copy(
            session, copy_id, actor=actor, native_role=request.state.native_role,
            profile_root=request.app.state.desktop_profile_root)
    )

    def chunks():
        with stream:
            while chunk := stream.read(1024 * 1024):
                yield chunk

    return StreamingResponse(
        chunks(), media_type="application/octet-stream", background=BackgroundTask(stream.close),
        headers={"Content-Length": str(copy.size_bytes), "X-Content-SHA256": copy.sha256,
                 "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
