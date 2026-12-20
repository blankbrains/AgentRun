from __future__ import annotations

import pytest
from fastapi import HTTPException

from agentrun.auth import (
    ROLE_ADMIN,
    ROLE_APPROVER,
    ROLE_REQUESTER,
    ROLE_VIEWER,
    has_roles,
    resolve_principal,
)


def test_role_headers_resolve_principal_and_hierarchy():
    p = resolve_principal({"X-AgentRun-Actor": "alice", "X-AgentRun-Roles": "admin"})
    assert p.actor == "alice"
    assert p.role_header_present is True
    assert p.has(ROLE_ADMIN) and p.has(ROLE_APPROVER) and p.has(ROLE_REQUESTER) and p.has(ROLE_VIEWER)

    approver = resolve_principal({"x-agentrun-role": "approver", "x-forwarded-user": "bob"})
    assert approver.actor == "bob"
    assert approver.has(ROLE_APPROVER) and approver.has(ROLE_REQUESTER)
    assert not approver.has(ROLE_ADMIN)

    viewer = resolve_principal({"x-forwarded-groups": "viewer,eng"})
    assert viewer.has(ROLE_VIEWER) and not viewer.has(ROLE_REQUESTER)

    # unknown role names are ignored, but the header still counts as present
    weird = resolve_principal({"x-agentrun-roles": "superuser"})
    assert weird.role_header_present is True and weird.roles == ()


def test_has_roles_backward_compatible_without_role_headers():
    anon = resolve_principal({})
    assert anon.role_header_present is False
    # open default: no role headers means legacy access is allowed
    assert has_roles(anon, ROLE_APPROVER, allow_anonymous=True) is True
    # strict mode: empty roles are refused
    assert has_roles(anon, ROLE_APPROVER, allow_anonymous=False) is False
    # a caller that sends role headers but lacks the required role is refused
    viewer = resolve_principal({"x-agentrun-roles": "viewer"})
    assert has_roles(viewer, ROLE_APPROVER, allow_anonymous=True) is False


class _Settings:
    def __init__(self, require_roles: bool):
        self.auth_require_roles = require_roles


class _State:
    def __init__(self, require_roles: bool):
        self.settings = _Settings(require_roles)


class _Request:
    def __init__(self, headers: dict[str, str], require_roles: bool = False):
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.app = type("App", (), {"state": _State(require_roles)})()


def test_require_role_enforces_when_enabled_and_allows_legacy():
    from agentrun.api.main import _require_role

    # default (roles not required): anonymous legacy calls pass
    _require_role(_Request({}), ROLE_APPROVER, ROLE_ADMIN)

    # role headers present but wrong role -> 403 even in legacy mode
    with pytest.raises(HTTPException) as exc:
        _require_role(_Request({"X-AgentRun-Roles": "viewer"}), ROLE_APPROVER, ROLE_ADMIN)
    assert exc.value.status_code == 403

    # strict mode: missing role headers -> 403, approver/admin passes
    with pytest.raises(HTTPException) as exc2:
        _require_role(_Request({}, require_roles=True), ROLE_APPROVER, ROLE_ADMIN)
    assert exc2.value.status_code == 403
    _require_role(_Request({"X-AgentRun-Roles": "approver"}, require_roles=True), ROLE_APPROVER, ROLE_ADMIN)
    _require_role(_Request({"X-AgentRun-Roles": "admin"}, require_roles=True), ROLE_APPROVER, ROLE_ADMIN)

    # viewer cannot register tasks
    with pytest.raises(HTTPException):
        _require_role(
            _Request({"X-AgentRun-Roles": "viewer"}), ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN
        )
