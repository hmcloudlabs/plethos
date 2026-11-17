from enum import StrEnum


class Role(StrEnum):
    """
    A user's role in the portal. Roles are Plethos' own concept, not an OIDC claim, so admins
    manage them in `/admin` without needing access to the IdP.
    """

    SUSPENDED = "suspended"
    DEFAULT = "default"
    LECTURER = "lecturer"
    ADMIN = "admin"


DEFAULT_ROLE = Role.DEFAULT

_ROLE_ORDER = list(Role)


def role_at_least(role: Role, minimum: Role) -> bool:
    """Whether `role` has at least the privileges of `minimum`."""

    return _ROLE_ORDER.index(role) >= _ROLE_ORDER.index(minimum)


def is_teaching_role(role: Role) -> bool:
    """Lecturers and admins, who get the higher cluster limit and the longer expiry period."""

    return role_at_least(role, Role.LECTURER)
