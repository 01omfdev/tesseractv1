"""Governance - role-based authorization for the review cockpit (P5-07).

No identity is asserted here. An actor is a name the caller supplies; SSO
(P5-06) remains the owner of proving that the name belongs to a person. This
module decides only what a named actor may do. The matrix is the single source
of truth: a permission not listed for a role is denied, an empty registry denies
everything, and there is no default role or default administrator.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final, Self


class Role(StrEnum):
    """The four roles named by B-S4."""

    PARTNER = "partner"
    EM = "em"
    CONSULTANT = "consultant"
    ADMIN = "admin"


class Permission(StrEnum):
    """One permission for each capability the cockpit serves."""

    VIEW_QUEUE = "view_queue"
    READ_CARD = "read_card"
    OPEN_EVIDENCE = "open_evidence"
    DECIDE_CARD = "decide_card"
    OVERRIDE = "override"
    VIEW_AUDIT = "view_audit"
    EXPORT_CSV = "export_csv"


_MATRIX: Final[Mapping[Role, frozenset[Permission]]] = MappingProxyType(
    {
        Role.PARTNER: frozenset(Permission),
        Role.EM: frozenset(
            {
                Permission.VIEW_QUEUE,
                Permission.READ_CARD,
                Permission.OPEN_EVIDENCE,
                Permission.DECIDE_CARD,
                Permission.VIEW_AUDIT,
                Permission.EXPORT_CSV,
            }
        ),
        Role.CONSULTANT: frozenset(
            {
                Permission.VIEW_QUEUE,
                Permission.READ_CARD,
                Permission.OPEN_EVIDENCE,
                Permission.EXPORT_CSV,
            }
        ),
        Role.ADMIN: frozenset(
            {
                Permission.VIEW_QUEUE,
                Permission.VIEW_AUDIT,
                Permission.EXPORT_CSV,
            }
        ),
    }
)
_NO_PERMISSIONS: Final[frozenset[Permission]] = frozenset()


def matrix() -> Mapping[Role, frozenset[Permission]]:
    """The whole policy; an unlisted permission is denied."""
    return _MATRIX


def permissions_for(role: Role) -> frozenset[Permission]:
    return _MATRIX[role]


class AuthorizationError(PermissionError):
    """A named actor asked for a permission its role does not grant."""

    def __init__(self, actor: str, permission: Permission, reason: str) -> None:
        self.actor = actor
        self.permission = permission
        self.reason = reason
        super().__init__(f"actor {actor!r} may not {permission.value}: {reason}")


class ActorRegistry:
    """An explicit actor-to-role mapping; an unknown actor has no role.

    There is no implicit identity: every actor that may act must be named in the
    mapping passed by the caller, and an empty mapping denies every request.
    """

    def __init__(self, actors: Mapping[str, Role]) -> None:
        clean: dict[str, Role] = {}
        for actor, role in actors.items():
            if not actor or actor != actor.strip() or "\n" in actor or "\r" in actor:
                raise ValueError("actor names must be non-blank single-line strings")
            try:
                clean[actor] = Role(role)
            except ValueError as exc:
                raise ValueError(f"actor {actor!r} has unknown role {role!r}") from exc
        self._actors: Mapping[str, Role] = MappingProxyType(clean)

    @classmethod
    def empty(cls) -> Self:
        return cls({})

    def actors(self) -> tuple[str, ...]:
        return tuple(self._actors)

    def role_for(self, actor: str) -> Role | None:
        return self._actors.get(actor)

    def permissions_for(self, actor: str) -> frozenset[Permission]:
        role = self._actors.get(actor)
        return _NO_PERMISSIONS if role is None else _MATRIX[role]

    def allows(self, actor: str, permission: Permission) -> bool:
        return permission in self.permissions_for(actor)

    def authorize(self, actor: str, permission: Permission) -> None:
        role = self._actors.get(actor)
        if role is None:
            raise AuthorizationError(actor, permission, "unknown actor")
        if permission not in _MATRIX[role]:
            raise AuthorizationError(actor, permission, f"role {role.value} does not grant it")


__all__ = [
    "ActorRegistry",
    "AuthorizationError",
    "Permission",
    "Role",
    "matrix",
    "permissions_for",
]

# RBAC permission matrix with role-based access
PERMISSION_MATRIX = {
    "admin": {"read": True, "write": True, "delete": True},
    "user": {"read": True, "write": False, "delete": False},
}
