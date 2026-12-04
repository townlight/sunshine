"""Desktop session module decisions come from Core's one staff role registry.

The old map lives here as data so every answer the registry gives can be
checked against the decision it replaced.
"""

from __future__ import annotations

import logging
import sys
import time

import pytest

from townlight_records.auth import desktop_session
from townlight_records.auth.desktop_session import NativeDesktopPrincipal

# The five roles and the module sets this module hard-coded before P2-S1D.
_OLD_ROLE_MODULES: dict[str, frozenset[str] | None] = {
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

_MODULE_IDS: tuple[str, ...] = tuple(
    sorted({module for modules in _OLD_ROLE_MODULES.values() if modules for module in modules})
)


def _principal(role: str) -> NativeDesktopPrincipal:
    return NativeDesktopPrincipal(
        email="staff@example.invalid",
        display_name="Synthetic Staff",
        role=role,
        expires_at_unix_seconds=int(time.time()) + 300,
    )


def _old_answer(role: str, module_id: str) -> bool:
    modules = _OLD_ROLE_MODULES[role]
    return modules is None or module_id in modules


@pytest.mark.parametrize("role", sorted(_OLD_ROLE_MODULES))
@pytest.mark.parametrize("module_id", _MODULE_IDS)
def test_registry_keeps_every_decision_for_the_five_roles(role, module_id):
    assert _principal(role).allows_module(module_id) is _old_answer(role, module_id)


def test_unknown_role_is_refused_for_every_module():
    principal = _principal("mayor")
    assert not any(principal.allows_module(module_id) for module_id in _MODULE_IDS)


def test_registry_answers_drive_the_decision_not_the_frozen_map(monkeypatch):
    from townlight_core.auth import roles

    monkeypatch.setattr(
        roles,
        "get_role",
        lambda role_id: roles.StaffRole(role_id, "Synthetic", roles.ROLE_KIND_STAFF,
                                        ("townlight_code",)),
    )
    principal = _principal("records-staff")
    assert principal.allows_module("townlight_code")
    assert not principal.allows_module("townlight_records")


@pytest.mark.parametrize("role", sorted(_OLD_ROLE_MODULES))
@pytest.mark.parametrize("module_id", _MODULE_IDS)
def test_frozen_copy_matches_when_registry_is_missing(monkeypatch, role, module_id):
    monkeypatch.setitem(sys.modules, "townlight_core.auth.roles", None)
    monkeypatch.setattr(desktop_session, "_frozen_copy_warned", False)
    assert _principal(role).allows_module(module_id) is _old_answer(role, module_id)


def test_frozen_copy_warns_once(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "townlight_core.auth.roles", None)
    monkeypatch.setattr(desktop_session, "_frozen_copy_warned", False)
    caplog.set_level(logging.WARNING, logger="townlight_records.auth.desktop_session")

    _principal("clerk").allows_module("townlight_meetings")
    _principal("clerk").allows_module("townlight_records")

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1


def test_unknown_role_is_refused_with_frozen_copy(monkeypatch):
    monkeypatch.setitem(sys.modules, "townlight_core.auth.roles", None)
    monkeypatch.setattr(desktop_session, "_frozen_copy_warned", False)
    principal = _principal("mayor")
    assert not any(principal.allows_module(module_id) for module_id in _MODULE_IDS)
