"""Lightweight operator roles for a single-tenant internal platform.

AgentRun is intentionally not a full identity provider: a gateway (SSO / OAuth
proxy) authenticates users and passes their identity and roles as headers.
This module turns those headers into a small role model used by the API:

    requester   submit runs / tasks, view their own tenant data
    approver    decide human-in-the-loop approvals, deactivate memories
    admin       everything, including config-free operations and deletes
    viewer      read-only (no mutating endpoints)

Role resolution order (first non-empty wins):
    1. ``X-AgentRun-Roles`` (comma separated: "admin,approver")
    2. ``X-AgentRun-Role`` (single role)
    3. ``X-Forwarded-Groups`` (comma separated group names mapped to roles;
       a group literally named admin/approver/requester/viewer counts directly)

When ``AGENTRUN_AUTH_REQUIRE_ROLES`` is false (default) unknown roles map to
``requester`` for backward compatibility; when enabled, mutating endpoints fail
closed with 403.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

ROLE_REQUESTER = "requester"
ROLE_APPROVER = "approver"
ROLE_ADMIN = "admin"
ROLE_VIEWER = "viewer"
KNOWN_ROLES: tuple[str, ...] = (ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN, ROLE_VIEWER)

# Role hierarchy: admin implies approver + requester; approver implies requester.
_IMPLIES: dict[str, frozenset[str]] = {
    ROLE_ADMIN: frozenset({ROLE_ADMIN, ROLE_APPROVER, ROLE_REQUESTER, ROLE_VIEWER}),
    ROLE_APPROVER: frozenset({ROLE_APPROVER, ROLE_REQUESTER}),
    ROLE_REQUESTER: frozenset({ROLE_REQUESTER}),
    ROLE_VIEWER: frozenset({ROLE_VIEWER}),
}


@dataclass(frozen=True)
class Principal:
    """Resolved caller identity for one request."""

    actor: str = "anonymous"
    roles: tuple[str, ...] = field(default_factory=tuple)
    role_header_present: bool = False
    raw_roles: tuple[str, ...] = field(default_factory=tuple)

    def has(self, role: str) -> bool:
        return any(role in _IMPLIES.get(r, frozenset()) for r in self.roles)

    @property
    def effective_roles(self) -> tuple[str, ...]:
        out: set[str] = set()
        for r in self.roles:
            out |= _IMPLIES.get(r, {r})
        return tuple(sorted(out))


def _split(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip().lower() for part in value.replace(";", ",").split(",") if part.strip()]


def resolve_principal(headers: object) -> Principal:
    """Build a Principal from request headers (works with Starlette Headers or a dict)."""
    if isinstance(headers, dict):
        lowered = {str(k).lower(): v for k, v in headers.items()}
        get = lowered.get
    else:
        get = getattr(headers, "get")

    actor = (
        get("x-agentrun-actor")
        or get("x-forwarded-user")
        or get("x-forwarded-preferred-username")
        or ""
    ).strip()[:128] or "anonymous"

    raw_roles = _split(get("x-agentrun-roles"))
    if not raw_roles:
        raw_roles = _split(get("x-agentrun-role"))
    if not raw_roles:
        raw_roles = _split(get("x-forwarded-groups"))
    present = bool(raw_roles)
    roles = tuple(r for r in raw_roles if r in KNOWN_ROLES)
    return Principal(actor=actor, roles=roles, role_header_present=present, raw_roles=tuple(raw_roles))


def has_roles(principal: Principal, *required: str, allow_anonymous: bool = True) -> bool:
    """Whether the principal satisfies any of ``required`` role names."""
    if any(principal.has(role) for role in required):
        return True
    # Backward compatibility: deployments without role headers keep working.
    if allow_anonymous and not principal.role_header_present:
        return True
    return False
