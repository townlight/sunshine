"""Compatibility boundary for the desktop's existing native authenticated session."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


# The one place Records' module ids join Core's role registry. Records names a
# module ``townlight_<name>``; Core's registry currently uses the same names, so
# every entry is an identity mapping today. If either side renames a module, the
# translation changes here and nowhere else.
_CORE_MODULE_TO_RECORDS: dict[str, str] = {
    "townlight_meetings": "townlight_meetings",
    "townlight_notice": "townlight_notice",
    "townlight_access": "townlight_access",
    "townlight_311": "townlight_311",
    "townlight_comms": "townlight_comms",
    "townlight_parks": "townlight_parks",
    "townlight_utilities": "townlight_utilities",
    "townlight_library": "townlight_library",
    "townlight_elections": "townlight_elections",
    "townlight_records": "townlight_records",
    "townlight_code": "townlight_code",
}

# Frozen copy of the five-role map this module used before it read Core's
# registry. It is the fallback only when the pinned Core has no registry yet.
# Remove it when the Phase 2 release pins a Core that ships
# ``townlight_core.auth.roles``.
_FROZEN_ROLE_MODULES: dict[str, frozenset[str] | None] = {
    "local-admin": None,
    "city-staff": None,
    "clerk": frozenset(
        {
            "townlight_meetings",
            "townlight_notice",
            "townlight_access",
            "townlight_311",
            "townlight_comms",
            "townlight_parks",
            "townlight_utilities",
            "townlight_library",
            "townlight_elections",
        }
    ),
    "records-staff": frozenset({"townlight_records"}),
    "code-staff": frozenset({"townlight_code"}),
}

# Sentinel: the role is not in the registry (or the frozen fallback).
_UNKNOWN_ROLE = object()

_frozen_copy_warned = False


def _frozen_role_modules(role: str):
    global _frozen_copy_warned
    if not _frozen_copy_warned:
        _frozen_copy_warned = True
        logger.warning(
            "townlight_core.auth.roles is unavailable (pinned Core predates it); "
            "using the frozen staff role map. This fallback is removed at the "
            "Phase 2 release."
        )
    if role not in _FROZEN_ROLE_MODULES:
        return _UNKNOWN_ROLE
    return _FROZEN_ROLE_MODULES[role]


def _role_module_policy(role: str):
    """Return the modules ``role`` may open: None = all, a frozenset, or unknown.

    The registry is imported inside the function because Records still runs on
    the pinned pre-registry Core until the Phase 2 release.
    """
    try:
        from townlight_core.auth.roles import ALL_MODULES, get_role
    except ImportError:
        return _frozen_role_modules(role)
    try:
        registered = get_role(role)
    except (KeyError, TypeError):
        return _UNKNOWN_ROLE
    if ALL_MODULES in registered.modules:
        return None
    return frozenset(
        _CORE_MODULE_TO_RECORDS.get(module_id, module_id)
        for module_id in registered.modules
    )


def _role_is_known(role: str) -> bool:
    return _role_module_policy(role) is not _UNKNOWN_ROLE


def validate_native_public_proof(proof: str | None, *, profile_root: Path) -> None:
    """Authenticate the local shell, not a resident identity or staff role."""
    try:
        admin = _json_file(profile_root / "config" / "first-admin.json")
        if not isinstance(admin, dict) or not admin.get("email"):
            raise ValueError("Setup incomplete")
        key = bytes.fromhex((profile_root / "session-mac-secret.key").read_text().strip())
        if len(key) != 32 or not isinstance(proof, str):
            raise ValueError("Invalid proof")
        expected = hmac.new(key, b"townlight-native-public-records-v1", hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, proof):
            raise ValueError("Invalid proof")
    except (OSError, ValueError, TypeError):
        raise PermissionError("Public Records requires the configured local application.") from None


@dataclass(frozen=True)
class NativeDesktopPrincipal:
    email: str
    display_name: str
    role: str
    expires_at_unix_seconds: int

    def allows_module(self, module_id: str) -> bool:
        modules = _role_module_policy(self.role)
        if modules is _UNKNOWN_ROLE:
            return False
        return modules is None or module_id in modules


_shared_staff = ContextVar("desktop_shared_staff", default=None)


@contextmanager
def shared_staff_scope(profile_root: Path, proof: str, principal: NativeDesktopPrincipal):
    """Accept a host-authenticated staff identity only within its gated request."""
    token = _shared_staff.set((profile_root, proof, principal))
    try:
        yield
    finally:
        _shared_staff.reset(token)


def _json_file(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_native_session(
    proof: str | None,
    *,
    profile_root: Path,
    now_unix_seconds: int | None = None,
) -> NativeDesktopPrincipal:
    """Validate explicit proof against the current native session and account.

    This mirrors auth.rs's existing HMAC message, not a new login protocol.
    The service must not authenticate a caller merely because a desktop user
    is signed in: the caller must possess that session's proof. Checking the
    current files also preserves sign-out, expiry, disablement and credential
    or role-change invalidation. No secret or raw input appears in errors.
    """
    denied = "Sign in with an authorized Townlight desktop account."
    if not isinstance(proof, str) or len(proof) != 64:
        raise PermissionError(denied)
    shared = _shared_staff.get()
    if shared is not None:
        root, expected_proof, principal = shared
        now = int(time.time()) if now_unix_seconds is None else now_unix_seconds
        if (root != profile_root or not proof.isascii() or not hmac.compare_digest(proof, expected_proof)
                or principal.expires_at_unix_seconds <= now):
            raise PermissionError(denied)
        return principal
    try:
        supplied = bytes.fromhex(proof)
        config = profile_root / "config"
        session = _json_file(config / "local-session.json")
        admin = _json_file(config / "first-admin.json")
        if not isinstance(session, dict) or not isinstance(admin, dict):
            raise ValueError("Invalid native account state")  # noqa: TRY004
        email = session["email"]
        role = session["role"]
        expiry = session["expires_at_unix_seconds"]
        if (not isinstance(email, str) or not email.strip()
                or not isinstance(role, str) or not _role_is_known(role)
                or type(expiry) is not int or not 0 <= expiry <= (2**64 - 1)):
            raise ValueError("Invalid native session fields")
        now = int(time.time()) if now_unix_seconds is None else now_unix_seconds
        if expiry <= now:
            raise PermissionError(denied)

        normalized_email = email.strip().lower()
        if str(admin.get("email", "")).strip().lower() == normalized_email:
            account = admin
        else:
            users_path = config / "staff-users.json"
            users = _json_file(users_path) if users_path.is_file() else []
            if not isinstance(users, list) or any(not isinstance(u, dict) for u in users):
                raise ValueError("Invalid native user list")
            matches = [u for u in users
                       if str(u.get("email", "")).strip().lower() == normalized_email]
            if len(matches) != 1 or matches[0].get("active") is not True:
                raise PermissionError(denied)
            account = matches[0]
        verifier = account["passcode_hash"]
        account_email = account["email"]
        display_name = account["display_name"]
        if (account.get("role") != role or not isinstance(verifier, str) or not verifier
                or not isinstance(account_email, str) or not isinstance(display_name, str)):
            raise PermissionError(denied)
        key = bytes.fromhex((profile_root / "session-mac-secret.key").read_text().strip())
        if len(key) != 32 or len(supplied) != 32:
            raise PermissionError(denied)
        message = f"{account_email.lower()}\n{role}\n{expiry}\n{verifier}".encode()
        expected = hmac.new(key, message, hashlib.sha256).digest()
        saved = bytes.fromhex(session["session_hash"])
        if not hmac.compare_digest(supplied, saved) or not hmac.compare_digest(saved, expected):
            raise PermissionError(denied)
        return NativeDesktopPrincipal(normalized_email, display_name, role, expiry)
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise PermissionError(denied) from None
