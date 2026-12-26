"""Resolve native capabilities to an existing SQL actor without role elevation."""
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from townlight_records.auth.desktop_session import validate_native_session
from townlight_records.models.user import User, UserRole


async def mapped_native_actor(request, session, proof, module_id: str) -> User:
    try:
        principal = validate_native_session(proof, profile_root=request.app.state.desktop_profile_root)
    except PermissionError as error:
        raise HTTPException(401, str(error)) from None
    if (module_id not in request.app.state.desktop_enabled_modules
            or not principal.allows_module(module_id)):
        raise HTTPException(403, "This account/profile cannot use this capability.")
    if not request.app.state.desktop_domain_enabled:
        raise HTTPException(503, "Domain migration is not activated; no work was accepted.")
    user = (await session.execute(select(User).where(func.lower(User.email) == principal.email))).scalar_one_or_none()
    expected_role = UserRole.ADMIN if principal.role == "local-admin" else UserRole.STAFF
    # The installed host may reconcile its own native-account links after a
    # native admin creates/disables/changes an account. Proof was validated
    # against current native files above; no HTTP role or user ID is trusted.
    sync = getattr(request.app.state, "desktop_identity_sync", None)
    if sync is not None and (user is None or user.role != expected_role or not user.is_active):
        for attempt in range(2):
            try:
                await sync(session)
                await session.flush()
                user = await session.scalar(select(User).where(func.lower(User.email) == principal.email))
                # Validate before commit so reconciliation writes are only durable
                # when the mapped actor is safe to use. Committing here prevents an
                # outer request's uncommitted native_account_links write from
                # self-deadlocking a nested Library request that reconciles the
                # same fresh actor on its own SQL session.
                if (user is None or not user.is_active or user.must_change_password
                        or user.role != expected_role):
                    raise ValueError
                await session.commit()
                break
            except ValueError:
                await session.rollback()
                raise HTTPException(403, "Native identity reconciliation requires administrator attention.") from None
            except IntegrityError:
                # Concurrent first requests on a fresh profile can reconcile the
                # same new native accounts at once. The other request won the
                # insert and committed its rows; roll back and use them. Run the
                # sync once more only if those committed rows are missing or not
                # usable for this actor.
                await session.rollback()
                user = await session.scalar(select(User).where(func.lower(User.email) == principal.email))
                if (user is not None and user.is_active and not user.must_change_password
                        and user.role == expected_role):
                    break
                if attempt == 1:
                    raise HTTPException(403, "Native identity reconciliation requires administrator attention.") from None
            except Exception:
                await session.rollback()
                raise
    if (user is None or not user.is_active or user.must_change_password or user.role != expected_role):
        raise HTTPException(403, "The native account has no valid mapped identity.")
    request.state.native_actor_id = user.id
    request.state.native_role = principal.role
    return user
